"""Run the packaged extension on a fresh virtual GNOME monitor and private D-Bus."""
from contextlib import ExitStack
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

from PIL import Image, ImageChops
from input_checks import check_input

HERE = Path(__file__).resolve().parent
BUILD = HERE.parents[1] / "build"
UUID = "layer-shell-bridge@local"
PACKAGE = BUILD / f"{UUID}.zip"
GEOMETRY = (312, 352, 712, 416)
FOCUS = ["Fullscreen bridge test", True, False]


def wait_for(predicate, message, timeout=12):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(.05)
    raise RuntimeError(message)


def stop(process):
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()


def check(work, results, wob):
    run = work / "run"
    bus = "unix:path=" + str(run / "bus")
    env = {
        "PATH": os.defpath + ":/usr/local/bin", "LANG": "C.UTF-8",
        "HOME": str(work / "home"), "XDG_RUNTIME_DIR": str(run),
        "XDG_DATA_HOME": str(work / "data"), "XDG_CONFIG_HOME": str(work / "config"),
        "XDG_CACHE_HOME": str(work / "cache"), "XDG_STATE_HOME": str(work / "state"),
        "XDG_DATA_DIRS": "/usr/local/share:/usr/share", "XDG_CURRENT_DESKTOP": "GNOME",
        "XDG_SESSION_TYPE": "wayland", "WAYLAND_DISPLAY": "gnome-test",
        "DBUS_SESSION_BUS_ADDRESS": bus, "DBUS_SYSTEM_BUS_ADDRESS": bus,
        "GSETTINGS_BACKEND": "keyfile", "GIO_USE_VFS": "local", "GTK_A11Y": "none",
        "NO_AT_BRIDGE": "1", "LIBGL_ALWAYS_SOFTWARE": "1", "GALLIUM_DRIVER": "llvmpipe",
        "BRIDGE_QA_DIR": str(work),
    }
    for key in ("HOME", "XDG_RUNTIME_DIR", "XDG_DATA_HOME", "XDG_CONFIG_HOME",
                "XDG_CACHE_HOME", "XDG_STATE_HOME"):
        Path(env[key]).mkdir(mode=0o700)
    extensions = Path(env["XDG_DATA_HOME"]) / "gnome-shell/extensions"
    shutil.copytree(HERE / "test-probe@local", extensions / "test-probe@local")

    def command(name):
        (work / "done").unlink(missing_ok=True)
        temp = work / "command.tmp"
        temp.write_text(name)
        temp.replace(work / "command")
        wait_for(lambda: (work / "done").is_file() and (work / "done").read_text() == name,
                 f"Test probe did not finish {name}")

    def capture(name, already_captured=False):
        if not already_captured:
            command(name)
        focus = json.loads((work / f"{name}.focus").read_text())
        assert focus == FOCUS, f"{name}: unexpected focus or fullscreen state: {focus}"
        path = results / f"{name}.png"
        shutil.copyfile(work / f"{name}.png", path)
        with Image.open(path) as image:
            return image.convert("RGB")

    def run_command(*args):
        subprocess.run(args, env=env, check=True, timeout=10)

    with ExitStack() as cleanup:
        def launch(name, *args, standard_input=None, environment=None):
            log = cleanup.enter_context((results / f"{name}.log").open("w"))
            proc = subprocess.Popen(args, stdin=standard_input, stdout=log,
                                    stderr=subprocess.STDOUT, env=environment or env)
            cleanup.callback(stop, proc)
            return proc

        launch("dbus", "dbus-daemon", "--session", "--nofork", f"--address={bus}")
        wait_for(lambda: (run / "bus").is_socket(), "private bus startup failed")
        run_command("gnome-extensions", "install", str(PACKAGE))
        schema_dir = extensions / UUID / "schemas"
        schema = "org.gnome.shell.extensions.layer-shell-bridge"
        run_command("gsettings", "set", "org.gnome.desktop.notifications", "show-banners", "false")
        run_command("gsettings", "set", "org.gnome.shell", "enabled-extensions",
                    "['test-probe@local', 'layer-shell-bridge@local']")
        shell = launch("shell", "gnome-shell", "--headless", "--no-x11",
                       "--wayland-display=gnome-test", "--virtual-monitor=1024x768")
        socket = run / "layer-shell-bridge-0"
        lock = run / "layer-shell-bridge-0.lock"
        wait_for(lambda: (work / "ready").exists() and socket.is_socket(),
                 "extension startup failed; see shell.log", 20)
        # Let Shell finish the startup animation before dismissing the overview.
        time.sleep(2)
        command("dismiss")
        launch("underlay", sys.executable, str(HERE / "underlay.py"))
        events = work / "events"
        cleanup.callback(lambda: shutil.copyfile(events, results / "input.log") if events.is_file() else None)
        wait_for(lambda: events.exists() and "active True" in events.read_text(),
                 "fullscreen test window did not take focus")
        time.sleep(.4)
        baseline = capture("baseline")
        assert baseline.size == (1024, 768)
        assert baseline.getpixel((450, 382)) == (32, 64, 102)

        def show_wob(log_name):
            proc = launch(log_name, wob, "-vv", "-c", str(HERE / "wob.ini"),
                          standard_input=subprocess.PIPE,
                          environment={**env, "WAYLAND_DISPLAY": socket.name, "WAYLAND_DEBUG": "client"})
            proc.stdin.write(b"65\n")
            proc.stdin.flush()
            wait_for(lambda: "400, 64" in (results / f"{log_name}.log").read_text(),
                     "wob never requested its configured size")
            time.sleep(.4)
            return proc

        client = show_wob("wob")
        overlay = capture("overlay")
        assert ImageChops.difference(baseline, overlay).getbbox() == GEOMETRY
        assert overlay.getpixel((450, 382)) == (83, 235, 176), "opaque fill color"
        background = baseline.getpixel((680, 382))
        expected = [(front * 128 + back * 127) / 255
                    for front, back in zip((7, 19, 34), background)]
        blended = overlay.getpixel((680, 382))
        assert all(abs(actual - target) <= 2 for actual, target in zip(blended, expected)), blended

        command("aim")
        time.sleep(.2)
        command("input")
        wait_for(lambda: "click 512 384" in events.read_text() and "key j" in events.read_text(),
                 "fullscreen window did not receive click and key at the overlay center")
        client.stdin.write(b"25\n")
        client.stdin.flush()
        time.sleep(.35)
        updated = capture("update")
        assert updated.getpixel((510, 382)) == blended, "wob did not redraw at 25%"

        # Editing preferences must not restart the running helper or disconnect clients.
        renamed = run / "bridge-renamed"
        run_command("gsettings", "--schemadir", str(schema_dir), "set", schema,
                    "display-name", repr(renamed.name))
        time.sleep(.25)
        assert socket.is_socket() and not renamed.exists(), "setting applied before re-enable"
        client.stdin.write(b"65\n")
        client.stdin.flush()
        time.sleep(.3)
        assert not ImageChops.difference(capture("after-setting"), overlay).getbbox()
        run_command("gnome-extensions", "disable", UUID)
        wait_for(lambda: not socket.exists() and not lock.exists(), "disable left a socket")
        assert not ImageChops.difference(capture("after-disable"), baseline).getbbox()
        run_command("gnome-extensions", "enable", UUID)
        old_socket, old_lock = socket, lock
        socket, lock = renamed, run / f"{renamed.name}.lock"
        wait_for(socket.is_socket, "re-enable did not publish the socket")
        assert not old_socket.exists() and not old_lock.exists(), "rename recreated old socket"
        second = show_wob("wob-reenabled")
        assert not ImageChops.difference(capture("reenabled"), overlay).getbbox()
        stop(second)
        time.sleep(.3)
        assert not ImageChops.difference(capture("after-exit"), baseline).getbbox()
        check_input(launch=launch, stop=stop, command=command, wait_for=wait_for,
                    capture=capture, run_command=run_command, socket=socket, env=env,
                    events=events, results=results, baseline=baseline, build=BUILD, uuid=UUID)
        stop(shell)
        wait_for(lambda: not socket.exists() and not lock.exists(), "Shell exit left a socket")
        shell_log = (results / "shell.log").read_text()
        for failure in ("has been already disposed", "runtime check failed", "JS ERROR",
                        "Layer shell bridge: input failed"):
            assert failure not in shell_log, f"Shell lifecycle failure: {failure}"


if __name__ == "__main__":
    reference = BUILD / "reference/wob"
    wob = shutil.which(os.environ.get("WOB") or shutil.which("wob") or str(reference))
    if not wob:
        sys.exit("Install wob or set WOB=/absolute/path/to/wob")
    if not PACKAGE.is_file():
        sys.exit("Build the extension with make package first")
    results = Path(tempfile.mkdtemp(prefix="gnome-verification-", dir=BUILD))
    print(f"Evidence: {results}", flush=True)
    with tempfile.TemporaryDirectory(prefix="lsb-gnome-", dir="/tmp") as temp:
        check(Path(temp), results, wob)
    print("PASS: packaged rendering, passive/interactive input, regions, grabs, ownership, restart and cleanup")
