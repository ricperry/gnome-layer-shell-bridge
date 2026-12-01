"""Signed outputs, default following, fractional hints and viewport commits."""
import importlib
from pathlib import Path
import struct
import tempfile

from wayland_client import words, string
Helper = importlib.import_module('check-input').Helper


def signed(value):
    return value if value < 2**31 else value - 2**32


def check(runtime):
    # Deliberately use a connector containing punctuation: every CLI property is
    # an independent argument, never a delimiter-separated specification.
    args = ['--output', 'left,odd', '-1536', '0', '1536', '864', '1920', '1080', '150',
            '--output', 'right', '0', '0', '1280', '720', '1920', '1080', '180',
            '--default-output', 'left,odd']
    helper = Helper(runtime, args)
    try:
        client = helper.client()
        outputs = []
        for name, global_id, version in client.global_entries:
            if name == 'wl_output':
                obj = client.new('output')
                client.send(client.registry, 0, words(global_id) + string(name) + words(4, obj))
                outputs.append(obj)
        fractional = client.bind('wp_fractional_scale_manager_v1', 1)
        viewporter = client.bind('wp_viewporter', 1)
        client.roundtrip()
        assert len(outputs) == 2
        geometry = [event for event in client.events if event[0] == 'output' and event[2] == 0]
        assert [signed(event[3][0]) for event in geometry] == [-1536, 0]
        assert all(event[3][1:3] == (1920, 1080) for event in client.events if event[0] == 'output' and event[2] == 1)

        def surface(explicit=0):
            surface, layer = client.new('surface'), client.new('layer')
            viewport, scale = client.new('viewport'), client.new('fractional')
            client.send(client.compositor, 0, words(surface))
            client.send(client.shell, 0, words(layer, surface, explicit, 3) + string('outputs-test'))
            client.send(viewporter, 1, words(viewport, surface))
            client.send(fractional, 1, words(scale, surface))
            client.send(layer, 0, words(200, 80))
            client.send(viewport, 2, words(200, 80))
            client.send(surface, 6)
            client.roundtrip()
            client.attach(surface, client.buffer(250, 100))
            client.roundtrip()
            helper.pump()
            return surface, layer, viewport, scale

        auto = surface()
        fixed = surface(outputs[0])
        ids = [f[0] for f, _ in helper.records if f[8] == 0]
        assert len(ids) == 2
        aid, bid = ids
        state = next(f for f, _ in reversed(helper.states(aid)))
        assert (signed(state[1]), signed(state[2]), state[5], state[6]) == (-868, 392, 200, 80)
        image_count = len([f for f, _ in helper.records if f[8] == 0])
        helper.send(8, detail=1)
        helper.wait(lambda: signed(helper.states(aid)[-1][0][1]) == 540, 'default output transition')
        assert signed(helper.states(bid)[-1][0][1]) == -868
        client.roundtrip()
        scales = [e[3][0] for e in client.events if e[1] == auto[3] and e[2] == 0]
        assert scales == [150, 180], scales
        assert any(e[1] == auto[0] and e[2] == 1 and e[3] == (outputs[0],) for e in client.events)
        assert any(e[1] == auto[0] and e[2] == 0 and e[3] == (outputs[1],) for e in client.events)
        assert len([f for f, _ in helper.records if f[8] == 0]) == image_count

        # Crop and destination are committed; no extra image upload is needed.
        before = len(helper.records)
        client.send(auto[2], 1, words(25 * 256, 10 * 256, 200 * 256, 80 * 256))
        client.send(auto[2], 2, words(100, 40))
        client.roundtrip(); helper.pump()
        assert len(helper.records) == before
        client.send(auto[0], 6); client.roundtrip(); helper.pump()
        crop = [item for item in helper.records if item[0][0] == aid and item[0][8] == 5][-1]
        assert crop[0][5:7] == [100, 40]
        assert struct.unpack('<4i', crop[1]) == (6400, 2560, 51200, 20480)
        assert len([f for f, _ in helper.records if f[8] == 0]) == image_count
        # Integer scale without a new attachment updates cached logical size.
        client.send(fixed[2], 0)
        client.send(fixed[0], 8, words(2))
        client.send(fixed[0], 6); client.roundtrip(); helper.pump()
        assert helper.states(bid)[-1][0][5:7] == [125, 50]
        # Signed global origin plus explicit logical edge margins.
        client.send(fixed[1], 1, words(5))  # TOP | LEFT
        client.send(fixed[1], 3, words(13, 0, 0, 17))
        client.send(fixed[0], 6); client.roundtrip(); helper.pump()
        edge = helper.states(bid)[-1][0]
        assert (signed(edge[1]), signed(edge[2])) == (-1519, 13)
        # Identical commits are silent on the helper transport.
        before = len(helper.records)
        client.send(auto[0], 6); client.roundtrip(); helper.pump()
        assert len(helper.records) == before
    except Exception:
        helper.log.seek(0)
        print(helper.log.read().decode())
        raise
    finally:
        helper.close()


if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='bridge-output-test-') as temp:
        check(Path(temp))
    print('PASS: signed output geometry, explicit/default targets, fractional hints, enter/leave and bufferless viewport/scale')
