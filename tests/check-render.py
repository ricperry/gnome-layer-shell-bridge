"""Damage transactions, paint batches, remapping and stalled-reader bounds."""
import importlib
import os
from pathlib import Path
import struct
import tempfile
from wayland_client import words

Helper = importlib.import_module('check-input').Helper


def image(client, width=200, height=80, rectangles=()):
    pixels = bytearray(words(0xff226644) * (width * height))
    for x, y, w, h, color in rectangles:
        for row in range(y, y + h):
            pixels[(row * width + x) * 4:(row * width + x + w) * 4] = words(color) * w
    fd = os.memfd_create('render-test', os.MFD_CLOEXEC)
    try:
        os.write(fd, pixels)
        pool, buffer = client.new('pool'), client.new('buffer')
        client.send(client.shm, 0, words(pool, len(pixels)), fd)
        client.send(pool, 0, words(buffer, 0, width, height, width * 4, 0))
        client.send(pool, 1)
        return buffer
    finally:
        os.close(fd)


def check(runtime):
    helper = Helper(runtime)
    try:
        client = helper.client(False)
        surface, layer = client.surface(rectangles=())
        helper.pump()
        sid = next(f[0] for f, _ in helper.records if f[8] == 0)

        def submit(damage=(), rectangles=(), width=200, height=80):
            for rect in damage: client.send(surface, 9, words(*rect))
            buffer = image(client, width, height, rectangles)
            client.attach(surface, buffer)
            client.roundtrip(); helper.pump()
            assert any(e[1] == buffer and e[2] == 0 for e in client.events), 'buffer release waits on presentation'
            return [(f, p) for f, p in helper.records if f[8] in (0, 8)][-1]

        fields, data = submit(((10, 20, 30, 10), (50, 30, 10, 10)),
                              ((10, 20, 30, 10, 0xffaa0000), (50, 30, 10, 10, 0xff00bb00)))
        assert fields[8] == 8 and fields[1:3] == [10, 20] and fields[5:7] == [50, 20]
        assert len(data) == 50 * 20 * 4 and tuple(data[:4]) == (170, 0, 0, 255)
        assert tuple(data[30 * 4:31 * 4]) == (34, 102, 68, 255), 'patch union lost unchanged pixels'
        # Damage is double-buffered and consumed even on a bufferless commit.
        client.send(surface, 9, words(0, 0, 5, 5)); client.send(surface, 6)
        client.roundtrip(); helper.pump()
        assert submit()[0][8] == 0, 'stale damage survived commit'
        assert submit(((0, 0, 5, 5),), width=202)[0][8] == 0, 'resize became a patch'
        assert submit(((0, 0, 200, 80),))[0][8] == 0, 'large damage became a patch'

        def request(commit=True):
            cb = client.new('frame-test')
            client.send(surface, 3, words(cb))
            if commit: client.send(surface, 6)
            client.roundtrip(); helper.pump()
            return cb

        first = request()
        marker = [f for f, _ in helper.records if f[8] == 9][-1]
        cookie = marker[3]
        second = request(False)
        assert not any(e[1] == first for e in client.events)
        helper.send(13, sid, detail=cookie + 1); client.roundtrip(); helper.pump()
        assert not any(e[1] == first for e in client.events)
        helper.send(13, sid, detail=cookie)
        helper.wait(lambda: any(e[1] == first for e in client.events), 'paint callback')
        assert not any(e[1] == second for e in client.events), 'uncommitted request entered older paint batch'
        client.send(surface, 6); client.roundtrip(); helper.pump()
        next_cookie = [f for f, _ in helper.records if f[8] == 9][-1][3]
        assert next_cookie != cookie
        helper.send(13, sid, detail=cookie); client.roundtrip(); helper.pump()
        assert not any(e[1] == second for e in client.events)
        helper.send(13, sid, detail=next_cookie)
        helper.wait(lambda: any(e[1] == second for e in client.events), 'next paint batch')

        # Same-role hide/remap resets layer defaults and requires a fresh configure.
        client.send(layer, 1, words(5)); client.send(layer, 3, words(13, 0, 0, 17))
        client.send(surface, 6); client.roundtrip(); helper.pump()
        old_serial = [e[3][0] for e in client.events if e[1] == layer and e[2] == 0][-1]
        client.attach(surface, 0); client.roundtrip(); helper.pump()
        client.send(layer, 0, words(200, 80))
        client.send(surface, 6); client.roundtrip(); helper.pump()
        new_serial = [e[3][0] for e in client.events if e[1] == layer and e[2] == 0][-1]
        assert new_serial != old_serial
        fields, _ = submit()
        assert fields[1:3] == [412, 344], 'remap retained old layer anchors/margins'
        # Deliberately block stdout: coalescing must keep the latest complete canvas.
        before = len(helper.records)
        for n in range(80):
            client.send(surface, 9, words(0, 0, 200 if n == 0 else 2, 80 if n == 0 else 2))
            buffer = image(client, rectangles=((0, 0, 2, 2, 0xff000000 | n),))
            client.attach(surface, buffer); client.roundtrip(); client.send(buffer, 0)
        helper.wait(lambda: any(f[8] == 0 and tuple(p[:4]) == (0, 0, 79, 255)
                                for f, p in helper.records[before:]), 'latest stalled canvas')
        updates = [(f, p) for f, p in helper.records[before:] if f[8] in (0, 8)]
        assert len(updates) < 10, len(updates)
        assert updates[-1][0][8] == 0 and tuple(updates[-1][1][:4]) == (0, 0, 79, 255), [(f[8],tuple(p[:4])) for f,p in updates]
    finally:
        helper.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='bridge-render-') as temp:
        check(Path(temp))
    print('PASS: damage unions/fallback, buffer lifetime, paint batches, same-role remap and stalled coalescing')
