"""Independent xdg popup handshake, edge constraints, grab ownership and teardown."""
import importlib.util
from pathlib import Path
import tempfile
import time

from wayland_client import words

spec = importlib.util.spec_from_file_location("input_checks", Path(__file__).with_name("check-input.py"))
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
Helper = module.Helper


def popup_events(client, popup, opcode):
    return [e for e in client.events if e[1] == popup and e[2] == opcode]


def check(runtime):
    h = Helper(runtime)
    try:
        a, b = h.client(), h.client()
        parent, layer = a.surface()
        b.surface()
        h.wait(lambda: len(h.states()) >= 4, "parents mapped")
        aid = [f[0] for f, d in h.records if f[8] == 0][0]

        def press(client=a, id=aid, x=30, y=30):
            before = len(client.pointer_events(3))
            rev = h.state(id)[0]
            h.send(4, id, rev, x=x, y=y)
            h.send(2, id, rev, x=x, y=y, detail=0x111, value=1)
            h.wait(lambda: len(client.pointer_events(3)) > before, "authenticated parent press")
            serial = client.pointer_events(3)[-1][3][0]
            h.send(2, id, rev, x=x, y=y, detail=0x111, value=0)
            h.wait(lambda: len(client.pointer_events(3)) > before + 1, "parent release")
            return serial

        serial = press()
        # A toolkit may allocate the future child wl_surface before its parent.
        precreated = a.new('surface'); a.send(a.compositor, 0, words(precreated))
        ps, px, pop = a.popup(parent_layer=layer, serial=serial)
        h.wait(lambda: any(f[8] == 7 and f[0] for f, d in h.records), "popup grab metadata")
        pid = [f[0] for f, d in h.records if f[8] == 0][-1]
        assert a.popup_configured[pop] == (184, 64, 180, 96)
        sequence = [(e[0], e[2]) for e in a.events if e[1] in (px, pop)]
        assert sequence[:2] == [("popup", 0), ("xdg_surface", 0)]
        assert h.state(pid)[1] == 1
        before = len(a.pointer_events(3))
        # A different client's valid surface cannot take over a popup grab.
        bid = [f[0] for f, d in h.records if f[8] == 0][1]
        h.send(4, bid, h.state(bid)[0]); h.send(2, bid, h.state(bid)[0], detail=0x110, value=1)
        h.send(4, pid, h.state(pid)[0], x=20, y=20)
        h.send(2, pid, h.state(pid)[0], x=20, y=20, detail=0x110, value=1)
        h.send(2, pid, h.state(pid)[0], x=20, y=20, detail=0x110, value=0)
        h.wait(lambda: len(a.pointer_events(3)) == before + 2, "popup owns input")
        assert not b.pointer_events(3)

        # Repositioned/configure/xdg configure order; ack applies only on commit.
        old = h.state(pid)[0]
        pos = a.positioner(anchor=(0, 0, 1, 1))
        a.send(pop, 2, words(pos, 77)); a.send(pos, 0); a.roundtrip(); h.pump()
        assert h.state(pid)[0] == old
        assert [(e[0], e[2]) for e in a.events if e[1] in (px, pop)][-3:] == [
            ("popup", 2), ("popup", 0), ("xdg_surface", 0)]
        a.send(ps, 6); a.roundtrip()
        h.wait(lambda: h.state(pid)[0] != old, "reposition applied on commit")
        # Nested grabs need a fresh authenticated event and correct parent.
        nested_serial = press(a, pid, 20, 20)
        ns, nx, nested = a.popup(parent_xdg=px, serial=nested_serial, anchor=(10, 10, 1, 1), surface=precreated)
        h.wait(lambda: [f for f, d in h.records if f[8] == 7][-1][0] != pid, "nested topmost grab")
        # Parent layer destruction dismisses deepest first and removes all images.
        a.send(layer, 7); a.roundtrip(); h.pump()
        assert popup_events(a, pop, 1) and popup_events(a, nested, 1)
        done = [e[1] for e in a.events if e[0] == "popup" and e[2] == 1]
        assert done[-2:] == [nested, pop]
        assert [f for f, d in h.records if f[8] == 7][-1][0] == 0

        # Each edge uses the output's bounds, including flip and slide.
        a.close(); h.clients.remove(a)
        # A same-client press token is one-use; older tokens fall out of the
        # bounded ledger even if the client retains their serial numbers.
        a = h.client(); parent, layer = a.surface(); h.pump()
        aid = [f[0] for f, d in h.records if f[8] == 0][-1]
        authenticated = press(a, aid)
        ps, px, popup = a.popup(parent_layer=layer, serial=authenticated)
        a.send(popup, 0); a.send(px, 0); a.send(ps, 0); a.roundtrip()
        ps, px, rejected = a.popup(parent_layer=layer, serial=authenticated, attach=False)
        assert popup_events(a, rejected, 1), "consumed serial was accepted twice"
        a.send(rejected, 0); a.send(px, 0); a.send(ps, 0); a.roundtrip()
        stale = press(a, aid)
        for i in range(65): press(a, aid)
        ps, px, rejected = a.popup(parent_layer=layer, serial=stale, attach=False)
        assert popup_events(a, rejected, 1), "expired ledger entry was accepted"
        a.send(rejected, 0); a.send(px, 0); a.send(ps, 0); a.roundtrip()
        ps, px, popup = a.popup(parent_layer=layer)
        a.auto_ack = False
        for token in range(34):
            pos = a.positioner(anchor=(10, 10, 1, 1))
            a.send(popup, 2, words(pos, token)); a.send(pos, 0)
        try:
            a.roundtrip()
        except (RuntimeError, BrokenPipeError):
            pass
        else:
            raise AssertionError("popup configure queue did not reach its cap")
        a.close(); h.clients.remove(a)
        a = h.client(); parent, layer = a.surface()
        for anchor_bits, margin in ((5, 0), (9, 0), (6, 0), (10, 0)):
            a.send(layer, 1, words(anchor_bits)); a.send(parent, 6); a.roundtrip()
            ps, px, pop = a.popup(parent_layer=layer, anchor=(190, 70, 1, 1))
            h.pump()
            fields = [f for f, d in h.records if f[8] == 0][-1]
            x, y = fields[1:3]
            x = x if x < 2**31 else x - 2**32
            y = y if y < 2**31 else y - 2**32
            assert 0 <= x <= 1024 - 180 and 0 <= y <= 768 - 96, fields
            a.send(pop, 0); a.send(px, 0); a.send(ps, 0); a.roundtrip()
        # A stolen or consumed serial is denied without assigning input ownership.
        ps, px, rejected = a.popup(parent_layer=layer, serial=serial, attach=False)
        assert popup_events(a, rejected, 1)
        a.send(rejected, 0); a.send(px, 0); a.send(ps, 0); a.roundtrip()

        # Layer configure backlog has a finite resource cap (32 outstanding).
        a.auto_ack = False
        for i in range(34):
            a.send(layer, 0, words(201 + i, 80)); a.send(parent, 6)
        try:
            a.roundtrip()
        except (RuntimeError, BrokenPipeError):
            pass
        else:
            raise AssertionError("unacknowledged layer configure queue did not reach its cap")
        a.close(); h.clients.remove(a)
    finally:
        h.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="lsb-popups-", dir="/tmp") as directory:
        check(Path(directory))
    print("PASS: xdg v3 configure order, owner grabs, nested teardown, reposition, edges and configure bounds")
