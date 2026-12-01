"""Exercise private socket safety without touching a desktop or session bus."""
import os
from pathlib import Path
import select
import socket
import subprocess
import tempfile

HELPER = Path(__file__).resolve().parents[1] / "build/bridge-helper"


def check(run):
    env = {**os.environ, "XDG_RUNTIME_DIR": str(run), "WAYLAND_DISPLAY": "desktop"}

    def reject(name):
        result = subprocess.run([HELPER, "--socket", name], env=env,
                                capture_output=True, timeout=3)
        assert result.returncode != 0, (name, result.stderr)

    for name in ("", ".", "..", "nested/socket", "bad\nname", "desktop", "x" * 108):
        reject(name)
    for name in ("bus", "occupied-file", "occupied-link", "occupied-lock"):
        path = run / name
        if name == "bus":
            listener = socket.socket(socket.AF_UNIX)
            listener.bind(str(path))
            listener.listen()
        elif name == "occupied-link":
            path.symlink_to("missing-target")
        elif name == "occupied-lock":
            path = run / (name + ".lock")
            path.write_text("retain this lock")
        else:
            path.write_text("retain this file")
        before = path.lstat()
        reject(name)
        after = path.lstat()
        assert (before.st_dev, before.st_ino) == (after.st_dev, after.st_ino)
        if name == "bus":
            client = socket.socket(socket.AF_UNIX)
            client.connect(str(path))
            connection, _ = listener.accept()
            connection.close()
            client.close()
            listener.close()

    # Basenames may contain spaces or Unicode; they need not have a prefix.
    for name in ("my overlay-\N{GREEK SMALL LETTER ALPHA}", "x" * (107 - len(os.fsencode(run)) - 1)):
        proc = subprocess.Popen([HELPER, "--socket", name], env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        try:
            assert select.select([proc.stderr], [], [], 3)[0], "startup timed out"
            assert b"bridge: ready" in proc.stderr.readline()
            assert (run / name).is_socket()
            assert (run / (name + ".lock")).is_file()
        finally:
            proc.terminate()
            proc.communicate(timeout=3)
        assert proc.returncode == 0
        assert not (run / name).exists()
        assert not (run / (name + ".lock")).exists()


with tempfile.TemporaryDirectory(prefix="lsb-sockets-", dir="/tmp") as temp:
    check(Path(temp))
print("PASS: socket validation, occupied bus/file/symlink/lock protection and cleanup")
