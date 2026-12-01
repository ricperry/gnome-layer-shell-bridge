"""Unpaced 60 Hz inverse-band producer; independent of frame-callback pacing."""

import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from wayland_client import Client, words

width, height, stripes = 200, 80, 12
on, off = words(0xFFEEEEEE), words(0xFF111111)


def encode(n):
    rows = []
    for invert in (0, 1):
        bands = [on if ((n >> bit) & 1) ^ invert else off for bit in range(stripes)]
        rows.append(
            (off * 4 + b"".join(pixel * 16 for pixel in bands) + off * 4)
            * (height // 2)
        )
    return b"".join(rows)


def buffer(c, data):
    fd = os.memfd_create("frame-bits", os.MFD_CLOEXEC)
    try:
        assert os.write(fd, data) == len(data)
        pool, buf = c.new("pool"), c.new("buffer")
        c.send(c.shm, 0, words(pool, len(data)), fd)
        c.send(pool, 0, words(buf, 0, width, height, width * 4, 0))
        c.send(pool, 1)
        return buf
    finally:
        os.close(fd)


def main():
    path = Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"]
    c = Client(path, pointer=False)
    try:
        surface, layer = c.surface(rectangles=())
        start = time.monotonic()
        for i in range(1, int(sys.argv[1]) + 1):
            deadline = start + (i - 1) / 60
            time.sleep(max(0, deadline - time.monotonic()))
            buf = buffer(c, encode(i))
            sent = time.monotonic_ns() // 1000
            c.attach(surface, buf)
            c.roundtrip()
            assert any(e[1] == buf and e[2] == 0 for e in c.events)
            c.send(buf, 0)
            print(
                json.dumps(
                    {"seq": i, "sent_us": sent, "ack_us": time.monotonic_ns() // 1000}
                ),
                flush=True,
            )
            c.events.clear()
        time.sleep(2)
    finally:
        c.close()


if __name__ == "__main__":
    main()
