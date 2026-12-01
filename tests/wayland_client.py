"""Small independent wire client for private-display protocol acceptance tests."""
import array
import json
import os
from pathlib import Path
import select
import socket
import struct
import sys
import time


def words(*values):
    return struct.pack("=" + "I" * len(values), *(v & 0xffffffff for v in values))


def string(value):
    encoded = value.encode() + b"\0"
    return words(len(encoded)) + encoded + b"\0" * (-len(encoded) % 4)


class Client:
    def __init__(self, path, pointer=True):
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.connect(str(path))
        self.socket.setblocking(False)
        self.next_id = 2
        self.types = {1: "display"}
        self.pending = b""
        self.events = []
        self.raw_events = []
        self.received_fds = []
        self.globals = {}
        self.global_entries = []
        self.configured = {}
        self.popup_configured = {}
        self.auto_ack = True
        self.registry = self.new("registry")
        self.send(1, 1, words(self.registry))
        self.roundtrip()
        self.compositor = self.bind("wl_compositor", 4)
        self.shm = self.bind("wl_shm", 1)
        self.shell = self.bind("zwlr_layer_shell_v1", 4)
        self.seat = self.bind("wl_seat", 5) if pointer else None
        self.pointer = self.get_pointer() if pointer else None
        self.roundtrip()

    def new(self, kind):
        result = self.next_id
        self.next_id += 1
        self.types[result] = kind
        return result

    def send(self, obj, opcode, payload=b"", fd=None):
        packet = words(obj, ((len(payload) + 8) << 16) | opcode) + payload
        ancillary = [] if fd is None else [(socket.SOL_SOCKET, socket.SCM_RIGHTS, array.array("i", [fd]))]
        # Test requests are small; sending never floods the server socket.
        self.socket.setblocking(True)
        try:
            sent = self.socket.sendmsg([packet], ancillary)
            if sent != len(packet):
                self.socket.sendall(packet[sent:])
        finally:
            self.socket.setblocking(False)

    def bind(self, name, version):
        global_id, advertised = self.globals[name]
        obj = self.new(name)
        self.send(self.registry, 0, words(global_id) + string(name) + words(min(version, advertised), obj))
        return obj

    def get_pointer(self):
        pointer = self.new("wl_pointer")
        self.send(self.seat, 0, words(pointer))
        return pointer

    def dispatch(self, timeout=0):
        if select.select([self.socket], [], [], timeout)[0]:
            chunk, ancillary, flags, _address = self.socket.recvmsg(65536, socket.CMSG_SPACE(256))
            for level, kind, data in ancillary:
                if level == socket.SOL_SOCKET and kind == socket.SCM_RIGHTS:
                    received = array.array('i'); received.frombytes(data[:len(data) - len(data) % received.itemsize])
                    self.received_fds.extend(received)
            if not chunk:
                raise RuntimeError("Wayland server disconnected")
            self.pending += chunk
        while len(self.pending) >= 8:
            obj, header = struct.unpack_from("=II", self.pending)
            size, opcode = header >> 16, header & 0xffff
            if size < 8:
                raise RuntimeError("Invalid Wayland message")
            if len(self.pending) < size:
                break
            payload = self.pending[8:size]
            self.pending = self.pending[size:]
            kind = self.types.get(obj, "unknown")
            self.raw_events.append((kind, obj, opcode, payload))
            if kind == "display" and opcode == 0:
                raise RuntimeError("Wayland protocol error: " + repr(payload))
            if kind == "registry" and opcode == 0:
                global_id, length = struct.unpack_from("=II", payload)
                name = payload[8:8 + length - 1].decode()
                version, = struct.unpack_from("=I", payload, 8 + ((length + 3) & ~3))
                self.globals[name] = (global_id, version)
                self.global_entries.append((name, global_id, version))
            if kind == "layer" and opcode == 0:
                serial, width, height = struct.unpack("=III", payload)
                self.configured[obj] = (width, height)
                if self.auto_ack:
                    self.send(obj, 6, words(serial))
            if kind == "xdg_surface" and opcode == 0 and self.auto_ack:
                self.send(obj, 4, payload)
            if kind == "popup" and opcode == 0:
                self.popup_configured[obj] = struct.unpack("=iiii", payload)
            self.events.append((kind, obj, opcode, tuple(struct.unpack("=" + "I" * (len(payload) // 4), payload))))

    def roundtrip(self):
        callback = self.new("callback")
        self.send(1, 0, words(callback))
        deadline = time.monotonic() + 3
        while not any(event[1] == callback and event[2] == 0 for event in self.events):
            if time.monotonic() > deadline:
                raise RuntimeError("Wayland roundtrip timed out")
            self.dispatch(.05)

    def region(self, surface, rectangles=(), subtract=(), null=False, commit=True):
        if null:
            self.send(surface, 5, words(0))
        else:
            region = self.new("region")
            self.send(self.compositor, 1, words(region))
            for rect in rectangles:
                self.send(region, 1, words(*rect))
            for rect in subtract:
                self.send(region, 2, words(*rect))
            self.send(surface, 5, words(region))
            self.send(region, 0)  # set_input_region has copy semantics.
        if commit:
            self.send(surface, 6)

    def buffer(self, width, height, color=0xff226644):
        fd = os.memfd_create("bridge-test", os.MFD_CLOEXEC)
        try:
            os.write(fd, words(color) * (width * height))
            pool, buffer = self.new("pool"), self.new("buffer")
            self.send(self.shm, 0, words(pool, width * height * 4), fd)
            self.send(pool, 0, words(buffer, 0, width, height, width * 4, 0))
            self.send(pool, 1)
        finally:
            os.close(fd)
        return buffer

    def attach(self, surface, buffer, commit=True):
        self.send(surface, 1, words(buffer, 0, 0))
        if commit:
            self.send(surface, 6)

    def surface(self, rectangles=((16, 16, 168, 48),), color=0xff226644):
        surface, layer = self.new("surface"), self.new("layer")
        self.send(self.compositor, 0, words(surface))
        self.send(self.shell, 0, words(layer, surface, 0, 3) + string("bridge-input-test"))
        self.send(layer, 0, words(200, 80))
        self.region(surface, rectangles)
        self.roundtrip()
        assert self.configured[layer] == (200, 80)
        self.attach(surface, self.buffer(200, 80, color))
        self.roundtrip()
        return surface, layer

    def pointer_events(self, opcode=None, pointer=None):
        return [e for e in self.events if e[0] == "wl_pointer" and
                (opcode is None or e[2] == opcode) and (pointer is None or e[1] == pointer)]

    def positioner(self, anchor=(16, 16, 168, 48), size=(180, 96), adjust=15):
        if not hasattr(self, "wm"):
            self.wm = self.bind("xdg_wm_base", 3)
        pos = self.new("positioner")
        self.send(self.wm, 1, words(pos))
        self.send(pos, 1, words(*size))
        self.send(pos, 2, words(*anchor))
        self.send(pos, 3, words(8))
        self.send(pos, 4, words(8))
        self.send(pos, 5, words(adjust))
        self.send(pos, 7)
        return pos

    def popup(self, parent_layer=None, parent_xdg=0, serial=None, anchor=(16, 16, 168, 48),
              size=(180, 96), attach=True, initial=True, surface=None):
        pos = self.positioner(anchor, size)
        if surface is None:
            surface = self.new("surface")
            self.send(self.compositor, 0, words(surface))
        xdg, popup = self.new("xdg_surface"), self.new("popup")
        self.send(self.wm, 2, words(xdg, surface))
        self.send(xdg, 2, words(popup, parent_xdg, pos))
        if parent_layer:
            self.send(parent_layer, 5, words(popup))
        if serial is not None:
            self.send(popup, 1, words(self.seat, serial))
        self.send(pos, 0)
        if initial:
            self.send(surface, 6)
            self.roundtrip()
        if attach:
            width, height = self.popup_configured.get(popup, (0, 0, *size))[2:]
            self.attach(surface, self.buffer(width, height, 0xffdd9944))
            self.roundtrip()
        return surface, xdg, popup

    def close(self):
        self.socket.close()
        for fd in self.received_fds:
            os.close(fd)
        self.received_fds.clear()


def interactive_main():
    client = Client(Path(os.environ["XDG_RUNTIME_DIR"]) / os.environ["WAYLAND_DISPLAY"])
    surface, layer = client.surface()
    print(json.dumps({"ready": True, "surface": surface}), flush=True)
    logged = len(client.events)
    menus = []
    while True:
        readable = select.select([client.socket, sys.stdin], [], [], 1)[0]
        if client.socket in readable:
            client.dispatch()
        if sys.stdin in readable:
            line = sys.stdin.readline()
            if not line:
                break
            command = line.strip()
            if command == "empty": client.region(surface)
            elif command == "pending-empty": client.region(surface, commit=False)
            elif command == "commit": client.send(surface, 6)
            elif command == "null": client.region(surface, null=True)
            elif command == "hole": client.region(surface, ((16, 16, 168, 48),), ((90, 20, 20, 40),))
            elif command == "normal": client.region(surface, ((16, 16, 168, 48),))
            elif command == "destroy-layer": client.send(layer, 7)
            elif command == "second": client.surface(color=0xff994422)
            elif command == "keyboard":
                keyboard = client.new("wl_keyboard")
                client.send(client.seat, 1, words(keyboard))
                client.send(layer, 4, words(2)); client.send(surface, 6)
            elif command in ("menu", "nested"):
                serial = [e for e in client.pointer_events(3) if e[3][-1] == 1][-1][3][0]
                menus.append(client.popup(parent_layer=layer if command == "menu" else None,
                    parent_xdg=menus[-1][1] if command == "nested" else 0,
                    serial=serial, anchor=(10, 10, 1, 1) if command == "nested" else (16, 16, 168, 48)))
            elif command == "close-menu":
                for ps, px, popup in reversed(menus):
                    client.send(popup, 0); client.send(px, 0); client.send(ps, 0)
                menus.clear()
            elif command == "quit": break
            else: raise RuntimeError("Unknown input test command: " + command)
            client.roundtrip()
            print(json.dumps({"done": command}), flush=True)
        for event in client.events[logged:]:
            if event[0] == "wl_pointer":
                print(json.dumps({"pointer": event[1], "opcode": event[2], "args": event[3]}), flush=True)
            elif event[0] in ("wl_keyboard", "popup"):
                print(json.dumps({"kind": event[0], "object": event[1], "event": event[2], "args": event[3]}), flush=True)
        logged = len(client.events)
    client.close()


if __name__ == "__main__":
    interactive_main()
