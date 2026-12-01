"""Protocol ownership, double buffering, serial, cursor and grab acceptance."""
import os
from pathlib import Path
import select
import struct
import subprocess
import tempfile
import time

from wayland_client import Client, words

BUILD = Path(__file__).resolve().parents[1] / "build"


class Helper:
    def __init__(self, runtime, output_args=()):
        self.path = runtime / "input-test"
        self.log = tempfile.TemporaryFile()
        self.process = subprocess.Popen([str(BUILD / "bridge-helper"), "--socket", self.path.name,
                                         "--width", "1024", "--height", "768", "--interactive", *output_args],
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=self.log,
                                        env={**os.environ, "XDG_RUNTIME_DIR": str(runtime)})
        self.pending = b""
        self.records = []
        self.clients = []
        self.wait(lambda: self.path.is_socket(), "private helper startup")

    def client(self, pointer=True):
        client = Client(self.path, pointer)
        self.clients.append(client)
        return client

    def pump(self):
        while select.select([self.process.stdout], [], [], 0)[0]:
            chunk = os.read(self.process.stdout.fileno(), 65536)
            if not chunk:
                self.log.seek(0)
                raise RuntimeError("Helper exited: " + self.log.read().decode())
            self.pending += chunk
        while len(self.pending) >= 40:
            magic, *fields = struct.unpack_from("<4s9I", self.pending)
            assert magic == b"LSB2"
            length = fields[7]
            if len(self.pending) < 40 + length:
                break
            self.records.append((fields, self.pending[40:40 + length]))
            self.pending = self.pending[40 + length:]
        for client in self.clients:
            client.dispatch()

    def wait(self, predicate, description):
        deadline = time.monotonic() + 3
        while not predicate():
            if time.monotonic() >= deadline:
                raise AssertionError("Timed out: " + description)
            self.pump()
            time.sleep(.005)
        self.pump()

    def states(self, id=None):
        return [(fields, struct.unpack("<" + "I" * (len(data) // 4), data))
                for fields, data in self.records if fields[8] == 2 and (id is None or fields[0] == id)]

    def state(self, id):
        self.pump()
        fields, state = self.states(id)[-1]
        return state

    def send(self, type, id=0, rev=0, x=20, y=20, detail=0, value=0, extra=0):
        self.process.stdin.write(b"LSI2" + struct.pack("<9I", type, id, rev, 123,
            round(x * 256) & 0xffffffff, round(y * 256) & 0xffffffff,
            detail, value & 0xffffffff, extra))
        self.process.stdin.flush()

    def close(self):
        for client in self.clients:
            client.close()
        self.process.terminate()
        self.process.wait(timeout=3)
        assert not self.path.exists() and not self.path.with_suffix(".lock").exists()
        self.log.close()


def check(runtime):
    helper = Helper(runtime)
    try:
        a, b, passive = helper.client(), helper.client(), helper.client(False)
        sa, la = a.surface()
        sb, lb = b.surface()
        passive.surface(rectangles=())
        helper.wait(lambda: len(helper.states()) >= 6, "three committed surfaces")
        ids = [fields[0] for fields, data in helper.records if fields[8] == 0]
        aid, bid, pid = ids
        ar = helper.state(aid)[0]
        assert helper.state(aid)[1:4] == (1, 0, 1)
        assert helper.state(pid)[1] == 0
        helper.send(1, aid, ar)
        helper.wait(lambda: len(a.pointer_events(0)) == 1, "owning client's enter")
        assert not b.pointer_events() and not passive.pointer_events()
        helper.send(2, bid, helper.state(bid)[0], detail=0x110, value=1)
        helper.send(2, aid, ar, detail=0x110, value=1)
        helper.wait(lambda: len(a.pointer_events(3)) == 1, "button press")
        helper.send(1, aid, ar, x=-20, y=20)
        helper.send(2, aid, ar, x=-20, y=20, detail=0x110, value=0)
        helper.wait(lambda: len(a.pointer_events(3)) == 2, "release outside implicit grab")
        assert [e[3][3] for e in a.pointer_events(3)] == [1, 0]
        assert not b.pointer_events(3)
        helper.send(1)
        helper.wait(lambda: len(a.pointer_events(1)) == 1, "leave after drag")

        # Region requests copy their object immediately and apply on commit only.
        state_count = len(helper.states(aid))
        a.region(sa, commit=False)
        a.roundtrip()
        helper.pump()
        assert len(helper.states(aid)) == state_count
        helper.send(1, aid, ar)
        helper.wait(lambda: len(a.pointer_events(0)) == 2, "pending region did not apply")
        a.send(sa, 6)
        a.roundtrip()
        helper.wait(lambda: len(helper.states(aid)) > state_count, "empty region commit")
        empty_rev = helper.state(aid)[0]
        assert helper.state(aid)[3] == 0 and not helper.state(aid)[2]
        events_before = len(a.pointer_events(3))
        helper.send(2, aid, ar, detail=0x110, value=1)  # stale revision
        helper.send(2, aid, empty_rev, detail=0x110, value=1)  # outside empty region
        helper.send(1)
        helper.wait(lambda: len(a.pointer_events(1)) == 2, "empty region focus leave")
        assert len(a.pointer_events(3)) == events_before

        a.region(sa, null=True)
        a.roundtrip()
        helper.wait(lambda: helper.state(aid)[2] == 1, "null region restores full surface")
        ar = helper.state(aid)[0]
        helper.send(1, aid, ar, x=1, y=1)
        helper.wait(lambda: len(a.pointer_events(0)) == 3, "null region edge enter")
        # Pixel-only/empty commits keep input revisions stable and emit no metadata.
        count = len(helper.states(aid))
        a.attach(sa, a.buffer(200, 80))
        a.send(sa, 6)
        a.roundtrip()
        helper.pump()
        assert len(helper.states(aid)) == count and helper.state(aid)[0] == ar

        a.region(sa, ((16, 16, 168, 48),), ((90, 20, 20, 40),))
        a.roundtrip()
        helper.wait(lambda: helper.state(aid)[0] != ar, "subtracted region")
        ar = helper.state(aid)[0]
        helper.send(1)
        helper.wait(lambda: len(a.pointer_events(1)) == 3, "reset focus")
        helper.send(1, aid, ar, x=100, y=30)
        helper.send(1, aid, ar, x=89, y=30)
        helper.wait(lambda: len(a.pointer_events(0)) == 4, "subtracted hole excluded")
        assert a.pointer_events(0)[-1][3][2:] == (89 * 256, 30 * 256)

        # Late resources get enter before receiving motion/buttons.
        late = a.get_pointer()
        a.roundtrip()
        assert a.pointer_events(0, late)
        serial = a.pointer_events(0, late)[-1][3][0]
        helper.send(3, aid, ar, x=89, y=30, detail=0, value=10 * 256)
        helper.wait(lambda: bool(a.pointer_events(4, late)), "axis routing")
        assert a.pointer_events(5, late)  # pointer frame

        # Core custom cursors: committed images, hotspot, hide and stale serial.
        cursor = a.new("surface")
        a.send(a.compositor, 0, words(cursor))
        a.attach(cursor, a.buffer(8, 8, 0xffaa4422))
        a.roundtrip()
        helper.wait(lambda: any(f[8] == 3 for f, d in helper.records), "precommitted cursor image")
        a.send(late, 0, words(serial, cursor, 2, 3))
        a.roundtrip()
        helper.wait(lambda: any(f[8] == 4 and f[3] == 2 for f, d in helper.records), "custom cursor selected")
        control = [f for f, d in helper.records if f[8] == 4][-1]
        assert control[1:4] == [2, 3, 2]
        images = sum(f[8] == 3 for f, d in helper.records)
        a.attach(cursor, a.buffer(8, 8, 0xff112233), commit=False)
        a.send(late, 0, words(serial, cursor, 4, 5))
        a.roundtrip()
        helper.pump()
        assert sum(f[8] == 3 for f, d in helper.records) == images, "set_cursor applied pending attach"
        a.send(cursor, 6)
        a.roundtrip()
        helper.wait(lambda: sum(f[8] == 3 for f, d in helper.records) == images + 1, "cursor commit")
        controls = sum(f[8] == 4 for f, d in helper.records)
        a.send(late, 0, words(serial - 1, 0, 0, 0))
        a.roundtrip()
        helper.pump()
        assert sum(f[8] == 4 for f, d in helper.records) == controls
        a.send(late, 0, words(serial, 0, 0, 0))
        a.roundtrip()
        helper.wait(lambda: [f for f, d in helper.records if f[8] == 4][-1][3] == 1, "cursor hide")

        # Destroy a pressed layer: no queued input can retarget a replacement.
        helper.send(2, aid, ar, x=89, y=30, detail=0x110, value=1)
        helper.wait(lambda: len(a.pointer_events(3)) == events_before + 2, "press reaches both pointer resources")
        a.send(la, 7)
        a.roundtrip()
        helper.wait(lambda: helper.records[-1][0][8] in (1, 4), "layer cleanup")
        sa2, la2 = a.surface()
        helper.wait(lambda: len({f[0] for f, d in helper.records if f[8] == 0}) == 4, "replacement surface")
        replacement = [f[0] for f, d in helper.records if f[8] == 0][-1]
        assert replacement != aid
        before = len(a.pointer_events(3))
        helper.send(2, aid, ar, detail=0x110, value=0)
        helper.send(1, replacement, helper.state(replacement)[0])
        helper.wait(lambda: a.pointer_events(0)[-1][3][1] == sa2, "replacement enter")
        assert len(a.pointer_events(3)) == before
        replacement_rev = helper.state(replacement)[0]
        helper.send(2, replacement, replacement_rev, detail=0x110, value=1)
        helper.wait(lambda: len(a.pointer_events(3)) == before + 2, "press before pointer unsubscribe")
        a.send(a.pointer, 1)
        a.send(late, 1)
        a.roundtrip()
        helper.wait(lambda: helper.state(replacement)[1] == 0, "last pointer resource cleanup")
        fresh = a.get_pointer()
        a.roundtrip()
        helper.wait(lambda: helper.state(replacement)[1] == 1, "pointer resubscribe")
        helper.send(2, replacement, replacement_rev, detail=0x110, value=0)
        helper.send(4, replacement, helper.state(replacement)[0])
        helper.wait(lambda: bool(a.pointer_events(0, fresh)), "new resource focus")
        assert not a.pointer_events(3, fresh), "new pointer received a predecessor's release"
        # Closing the transport while idle terminates and unlinks the display.
        helper.process.stdin.close()
        helper.process.wait(timeout=3)
        assert not helper.path.exists()
    finally:
        helper.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="lsb-input-", dir="/tmp") as temp:
        check(Path(temp))
    print("PASS: ownership, passive eligibility, regions, revisions, grabs, cursor serials and cleanup")
