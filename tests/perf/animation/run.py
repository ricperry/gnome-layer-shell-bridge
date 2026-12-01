import os
import json
import subprocess
import tempfile
import time
import shutil
import argparse
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
parser = argparse.ArgumentParser(
    description="Matched hardware normal/50ms-slow private GNOME animation measurement"
)
parser.add_argument("--tools", type=Path, default=ROOT / "build/perf-animation-tools")
parser.add_argument("--output", type=Path)
parser.add_argument("--wob", type=Path, default=ROOT / "build/reference/wob")
parser.add_argument("--seconds", type=float, default=8)
parser.add_argument("--repeats", type=int, default=2)
parser.add_argument("--software", action="store_true")
args = parser.parse_args()
SOURCE = args.tools.resolve()
evidence = (
    args.output.resolve()
    if args.output
    else Path(tempfile.mkdtemp(prefix="perf-animation-", dir=ROOT / "build"))
)
evidence.mkdir(parents=True, exist_ok=True)
UUID = "layer-shell-bridge@local"
HZ = os.sysconf("SC_CLK_TCK")
work = Path(tempfile.mkdtemp(prefix="lsb-p8-run-"))
print("EVIDENCE", work, flush=True)
env = {
    "PATH": os.defpath + ":/usr/local/bin",
    "LANG": "C.UTF-8",
    "XDG_DATA_DIRS": "/usr/local/share:/usr/share",
    "XDG_CURRENT_DESKTOP": "GNOME",
    "XDG_SESSION_TYPE": "wayland",
    "WAYLAND_DISPLAY": "p8-test",
    "GSETTINGS_BACKEND": "keyfile",
    "GIO_USE_VFS": "local",
    "GTK_A11Y": "none",
    "NO_AT_BRIDGE": "1",
    "P8_DIR": str(work),
}
for k, s in [
    ("HOME", "home"),
    ("XDG_RUNTIME_DIR", "run"),
    ("XDG_DATA_HOME", "data"),
    ("XDG_CONFIG_HOME", "config"),
    ("XDG_CACHE_HOME", "cache"),
    ("XDG_STATE_HOME", "state"),
]:
    env[k] = str(work / s)
    Path(env[k]).mkdir(mode=0o700)
bus = "unix:path=" + env["XDG_RUNTIME_DIR"] + "/bus"
env.update(DBUS_SESSION_BUS_ADDRESS=bus, DBUS_SYSTEM_BUS_ADDRESS=bus)
extensions = Path(env["XDG_DATA_HOME"]) / "gnome-shell/extensions"
bridge = extensions / UUID
shutil.copytree(SOURCE / "extension", bridge)
shutil.copy2(SOURCE / "bridge-helper", bridge / "bridge-helper")
(bridge / "bridge-helper").chmod(0o755)
probe = extensions / "p8-probe@local"
probe.mkdir()
shutil.copy2(Path(__file__).resolve().parent / "probe.js", probe / "extension.js")
(probe / "metadata.json").write_text(
    json.dumps(
        {
            "uuid": "p8-probe@local",
            "name": "P8 private probe",
            "description": "Measurement only",
            "shell-version": ["51"],
        }
    )
)
if args.software:
    env.update(LIBGL_ALWAYS_SOFTWARE="1", GALLIUM_DRIVER="llvmpipe")
processes = []


def launch(name, *args, pipe=False, environment=None):
    log = (work / (name + ".log")).open("w")
    p = subprocess.Popen(
        args,
        env=environment or env,
        stdin=subprocess.PIPE if pipe else subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
    processes.append(p)
    return p


def stop(p):
    if p.poll() is None:
        p.terminate()
        try:
            p.wait(timeout=5)
        except subprocess.TimeoutExpired:
            p.kill()
            p.wait()


def wait(test, message, timeout=25):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if test():
            return
        if (work / "error").exists():
            raise RuntimeError((work / "error").read_text())
        time.sleep(0.02)
    raise RuntimeError(message)


def call(*args):
    return subprocess.run(
        args, env=env, check=True, timeout=15, capture_output=True, text=True
    )


def command(c):
    (work / "done").unlink(missing_ok=True)
    (work / "command.tmp").write_text(c)
    (work / "command.tmp").replace(work / "command")
    wait(
        lambda: (work / "done").exists() and (work / "done").read_text() == c,
        "probe " + c,
    )


def stats(pid):
    p = Path("/proc") / str(pid)
    fields = (p / "stat").read_text().split(") ", 1)[1].split()
    status = dict(
        line.split(":", 1) for line in (p / "status").read_text().splitlines()
    )
    clients = {}
    for fd in (p / "fdinfo").iterdir():
        try:
            text = fd.read_text()
        except (FileNotFoundError, PermissionError):
            continue
        if "drm-driver:" not in text:
            continue
        props = dict(line.split(":", 1) for line in text.splitlines() if ":" in line)
        identifier = props.get("drm-client-id", fd.name).strip()
        clients[identifier] = {
            k: v.strip() for k, v in props.items() if k.startswith("drm-")
        }
    return {
        "cpu_s": (int(fields[11]) + int(fields[12])) / HZ,
        "rss_kib": int(status["VmRSS"].split()[0]),
        "drm": clients,
    }


def child_helper(pid):
    for child in (
        (Path("/proc") / str(pid) / "task" / str(pid) / "children").read_text().split()
    ):
        try:
            if (Path("/proc") / child / "comm").read_text().strip() == "bridge-helper":
                return int(child)
        except FileNotFoundError:
            pass
    return None


results = []
try:
    launch("bus", "dbus-daemon", "--session", "--nofork", "--address=" + bus)
    wait(lambda: Path(env["XDG_RUNTIME_DIR"] + "/bus").is_socket(), "private bus")
    call("gsettings", "set", "org.gnome.desktop.notifications", "show-banners", "false")
    call(
        "gsettings", "set", "org.gnome.desktop.interface", "enable-animations", "false"
    )
    call(
        "gsettings",
        "set",
        "org.gnome.shell",
        "enabled-extensions",
        "['p8-probe@local']",
    )
    shell = launch(
        "shell",
        "gnome-shell",
        "--headless",
        "--no-x11",
        "--wayland-display=p8-test",
        "--virtual-monitor=1024x768",
    )
    wait(lambda: (work / "ready").exists(), "private Shell")
    time.sleep(4)
    command("dismiss")
    observer = launch("observer", str(SOURCE / "observer"))
    wait(
        lambda: '"kind":"ready"' in (work / "observer.log").read_text(),
        "observer ready",
    )
    time.sleep(1)
    for repetition in range(args.repeats):
        for mode, delay in [("normal", 0), ("slow", 50)]:
            tag = f"{repetition}-{mode}"
            socket = Path(env["XDG_RUNTIME_DIR"]) / "layer-shell-bridge-0"
            call("gnome-extensions", "enable", UUID)
            wait(socket.is_socket, "helper socket")
            helper = child_helper(shell.pid)
            assert helper
            wob = launch(
                tag + "-wob",
                str(args.wob.resolve()),
                "-c",
                str(ROOT / "tests/headless/wob.ini"),
                pipe=True,
                environment={**env, "WAYLAND_DISPLAY": socket.name},
            )
            wob.stdin.write(b"50\n")
            wob.stdin.flush()
            time.sleep(0.25)
            command("start:" + str(delay))
            start = time.monotonic()
            start_us = int(start * 1e6)
            submissions = []
            samples = []
            index = 0
            next_tick = start
            next_sample = start
            duration = args.seconds
            while time.monotonic() - start < duration:
                now = time.monotonic()
                if now >= next_tick:
                    value = 10 + index % 81
                    wob.stdin.write(f"{value}\n".encode())
                    wob.stdin.flush()
                    submissions.append([int(time.monotonic() * 1e6), index, value])
                    index += 1
                    next_tick = start + index / 60
                if now >= next_sample:
                    samples.append(
                        {
                            "time_us": int(now * 1e6),
                            "shell": stats(shell.pid),
                            "helper": stats(helper),
                            "wob": stats(wob.pid),
                        }
                    )
                    next_sample = now + 0.25
                time.sleep(max(0, min(next_tick, next_sample) - time.monotonic()))
            end_us = int(time.monotonic() * 1e6)
            samples.append(
                {
                    "time_us": end_us,
                    "shell": stats(shell.pid),
                    "helper": stats(helper),
                    "wob": stats(wob.pid),
                }
            )
            command("stop")
            events = json.loads((work / "events.json").read_text())
            entry = {
                "tag": tag,
                "helper_pid": helper,
                "delay_ms": delay,
                "start_us": start_us,
                "end_us": end_us,
                "writes": submissions,
                "samples": samples,
                **events,
            }
            results.append(entry)
            (work / "results.json").write_text(json.dumps(results, indent=2))
            command("screenshot")
            shutil.copy2(work / "screenshot.png", work / (tag + ".png"))
            print(
                tag,
                "writes",
                len(submissions),
                "uploads",
                sum(e[0] == "upload" for e in events["events"]),
                "views",
                events["views"],
                "drm",
                samples[-1]["shell"]["drm"],
                flush=True,
            )
            stop(wob)
            call("gnome-extensions", "disable", UUID)
            wait(lambda: not socket.exists(), "helper stop")
            time.sleep(0.3)
    metadata = {
        "hardware_requested": not args.software,
        "software_forcing_env_absent": not args.software,
        "shell_pid": shell.pid,
        "candidate_manifest": json.loads((SOURCE / "manifest.json").read_text()),
        "observer": "Static fullscreen pixels, repeated 1x1 damage commits paced by native frame callbacks to request wp_presentation feedback. Same observer in both modes.",
    }
    (work / "metadata.json").write_text(json.dumps(metadata, indent=2))
finally:
    for p in reversed(processes):
        stop(p)
    for path in work.iterdir():
        if path.is_file():
            shutil.copy2(path, evidence / path.name)
    print("DONE", evidence, flush=True)
