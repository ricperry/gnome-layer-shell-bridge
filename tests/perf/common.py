"""Private-session lifecycle and Linux sampling shared by performance fixtures."""

from contextlib import ExitStack
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import time

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
UUID = "layer-shell-bridge@local"
HZ = os.sysconf("SC_CLK_TCK")
SWITCH_TOTALS = {}


def wait_for(test, message, timeout=25):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if test():
            return
        time.sleep(0.04)
    raise RuntimeError(message)


def stop(proc):
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()


def stats(pid):
    """Process aggregate CPU; retained switch deltas across sampled threads.

    Thread identity includes starttime to handle TID reuse. Departed threads keep
    their last totals. Threads born and exited between samples, and switches
    after the final observation of an exiting thread, remain unobservable.
    This is a lower-bound scheduler wakeup proxy, not hardware IRQ measurement.
    """
    path = Path("/proc") / str(pid)
    process_fields = (path / "stat").read_text().split(") ", 1)[1].split()
    ticks = int(process_fields[11]) + int(process_fields[12])
    identity = (pid, int(process_fields[19]))
    total = SWITCH_TOTALS.setdefault(
        identity, {"seen": {}, "voluntary": 0, "involuntary": 0}
    )
    for task in (path / "task").iterdir():
        try:
            fields = (task / "stat").read_text().split(") ", 1)[1].split()
            status = dict(
                line.split(":", 1)
                for line in (task / "status").read_text().splitlines()
            )
            thread = (int(task.name), int(fields[19]))
            current = (
                int(status["voluntary_ctxt_switches"]),
                int(status["nonvoluntary_ctxt_switches"]),
            )
            previous = total["seen"].get(thread, (0, 0))
            total["voluntary"] += max(0, current[0] - previous[0])
            total["involuntary"] += max(0, current[1] - previous[1])
            total["seen"][thread] = current
        except FileNotFoundError:
            continue
    status = dict(
        line.split(":", 1) for line in (path / "status").read_text().splitlines()
    )
    return {
        "cpu_s": ticks / HZ,
        "voluntary": total["voluntary"],
        "involuntary": total["involuntary"],
        "rss_kib": int(status["VmRSS"].split()[0]),
        "threads": int(status["Threads"]),
    }


def quantile(values, fraction):
    return (
        sorted(values)[max(0, math.ceil(len(values) * fraction) - 1)]
        if values
        else None
    )


def summarize(samples, role):
    first, last = samples[0], samples[-1]
    elapsed = last["time"] - first["time"]
    a, b = first[role], last[role]
    return {
        "cpu_percent_one_core": (b["cpu_s"] - a["cpu_s"]) / elapsed * 100,
        "voluntary_switches_per_s": (b["voluntary"] - a["voluntary"]) / elapsed,
        "involuntary_switches_per_s": (b["involuntary"] - a["involuntary"]) / elapsed,
        "rss_start_kib": a["rss_kib"],
        "rss_end_kib": b["rss_kib"],
        "rss_peak_kib": max(s[role]["rss_kib"] for s in samples),
        "threads_end": b["threads"],
    }


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def write_json(path, value):
    Path(path).write_text(json.dumps(value, indent=2) + "\n")


def harness_hashes():
    return {
        str(p.relative_to(HERE)): digest(p)
        for p in sorted(HERE.rglob("*"))
        if p.is_file()
        and p.suffix in (".py", ".js", ".c", ".json")
        and "__pycache__" not in p.parts
    }


def io_counts(pid):
    return {
        k: int(v)
        for k, v in (
            line.split(":")
            for line in (Path("/proc") / str(pid) / "io").read_text().splitlines()
        )
        if k in ("rchar", "wchar", "syscr", "syscw")
    }


class Session:
    """Own every process, environment variable and command channel we use."""

    def __init__(self, args, output):
        self.args, self.output = args, output
        self.cleanup = ExitStack()

    def __enter__(self):
        try:
            return self.start()
        except BaseException:
            self.cleanup.close()
            raise

    def __exit__(self, *exc):
        return self.cleanup.__exit__(*exc)

    def start(self):
        work = self.work = Path(
            self.cleanup.enter_context(
                tempfile.TemporaryDirectory(prefix="bridge-perf-", dir="/tmp")
            )
        )
        runtime = self.runtime = work / "run"
        # This callback runs after children stop, before their private HOME is removed.
        self.cleanup.callback(
            wait_for,
            lambda: (
                not any(
                    line.split()[4] == str(runtime / "doc")
                    for line in Path("/proc/self/mountinfo").read_text().splitlines()
                )
            ),
            "Private document portal did not unmount",
            10,
        )
        bus = "unix:path=" + str(runtime / "bus")
        env = self.env = {
            "PATH": os.defpath + ":/usr/local/bin",
            "LANG": "C.UTF-8",
            "HOME": str(work / "home"),
            "XDG_RUNTIME_DIR": str(runtime),
            "XDG_DATA_HOME": str(work / "data"),
            "XDG_CONFIG_HOME": str(work / "config"),
            "XDG_CACHE_HOME": str(work / "cache"),
            "XDG_STATE_HOME": str(work / "state"),
            "XDG_DATA_DIRS": "/usr/local/share:/usr/share",
            "XDG_CURRENT_DESKTOP": "GNOME",
            "XDG_SESSION_TYPE": "wayland",
            "WAYLAND_DISPLAY": "bridge-perf",
            "DBUS_SESSION_BUS_ADDRESS": bus,
            "DBUS_SYSTEM_BUS_ADDRESS": bus,
            "GSETTINGS_BACKEND": "keyfile",
            "GIO_USE_VFS": "local",
            "GTK_A11Y": "none",
            "NO_AT_BRIDGE": "1",
            "BRIDGE_QA_DIR": str(work),
            "BRIDGE_PERF_SCENARIO": self.args.scenario,
        }
        if self.args.gpu == "software":
            env.update(LIBGL_ALWAYS_SOFTWARE="1", GALLIUM_DRIVER="llvmpipe")
        for name in (
            "HOME",
            "XDG_RUNTIME_DIR",
            "XDG_DATA_HOME",
            "XDG_CONFIG_HOME",
            "XDG_CACHE_HOME",
            "XDG_STATE_HOME",
        ):
            Path(env[name]).mkdir(mode=0o700)
        extensions = Path(env["XDG_DATA_HOME"]) / "gnome-shell/extensions"
        shutil.copytree(HERE / "probe@local", extensions / "test-probe@local")
        if self.args.direct_waits:
            library = self.output / "waits.so"
            subprocess.run(
                [
                    "cc",
                    "-O2",
                    "-shared",
                    "-fPIC",
                    str(HERE / "waits.c"),
                    "-ldl",
                    "-o",
                    str(library),
                ],
                check=True,
            )
            self.wait_library = library
        self.launch("bus", "dbus-daemon", "--session", "--nofork", f"--address={bus}")
        wait_for(lambda: (runtime / "bus").is_socket(), "Private bus failed")
        self.call("gnome-extensions", "install", str(self.args.package.resolve()))
        self.call(
            "gsettings",
            "set",
            "org.gnome.desktop.notifications",
            "show-banners",
            "false",
        )
        self.call(
            "gsettings",
            "set",
            "org.gnome.shell",
            "enabled-extensions",
            "['test-probe@local']",
        )
        if self.args.scenario == "ime":
            self.call(
                "gsettings",
                "set",
                "org.gnome.desktop.input-sources",
                "sources",
                "[('ibus','anthy')]",
            )
        self.shell = self.launch(
            "shell",
            "gnome-shell",
            "--headless",
            "--no-x11",
            "--wayland-display=bridge-perf",
            "--virtual-monitor=1024x768",
        )
        wait_for(
            lambda: (work / "ready").exists(),
            "Private Shell startup failed; inspect shell.log",
        )
        time.sleep(10)
        self.command("dismiss")
        self.socket = runtime / "layer-shell-bridge-0"
        return self

    def launch(self, name, *argv, environment=None, pipe=False):
        log = self.cleanup.enter_context((self.output / f"{name}.log").open("w"))
        env = environment or self.env
        if name == "shell" and self.args.direct_waits:
            env = {**env, "LD_PRELOAD": str(self.wait_library)}
        process = subprocess.Popen(
            argv,
            env=env,
            stdout=log,
            stderr=subprocess.STDOUT,
            stdin=subprocess.PIPE if pipe else subprocess.DEVNULL,
        )
        self.cleanup.callback(stop, process)
        return process

    def call(self, *argv):
        return subprocess.run(
            argv, env=self.env, check=True, timeout=15, capture_output=True
        )

    def command(self, value):
        (self.work / "done").unlink(missing_ok=True)
        (self.work / "error").unlink(missing_ok=True)
        tmp = self.work / "command.tmp"
        tmp.write_text(value)
        tmp.replace(self.work / "command")

        def complete():
            if (self.work / "error").exists():
                raise RuntimeError((self.work / "error").read_text())
            return (self.work / "done").exists() and (
                self.work / "done"
            ).read_text() == value

        wait_for(complete, f"Probe command failed: {value}")

    def helper_pid(self):
        pid = str(self.shell.pid)
        for child in (
            (Path("/proc") / pid / "task" / pid / "children").read_text().split()
        ):
            try:
                if (
                    Path("/proc") / child / "comm"
                ).read_text().strip() == "bridge-helper":
                    return int(child)
            except FileNotFoundError:
                pass
        raise RuntimeError("Could not find private Shell helper")

    def enable(self):
        self.call("gnome-extensions", "enable", UUID)
        wait_for(self.socket.is_socket, "Bridge failed to start")
        return self.helper_pid()

    def disable(self):
        self.call("gnome-extensions", "disable", UUID)
        wait_for(lambda: not self.socket.exists(), "Bridge did not stop")

    def wait_counts(self, pid):
        return struct.unpack("=9Q", (self.work / f"waits-{pid}").read_bytes())

    def screenshot(self, name):
        self.command("screenshot")
        path = self.output / f"{name}.png"
        shutil.copyfile(self.work / "screenshot.png", path)
        return path

    def wob(self, name, value=50):
        process = self.launch(
            name,
            self.args.wob,
            "-c",
            str(ROOT / "tests/headless/wob.ini"),
            environment={**self.env, "WAYLAND_DISPLAY": self.socket.name},
            pipe=True,
        )
        process.stdin.write(f"{value}\n".encode())
        process.stdin.flush()
        return process
