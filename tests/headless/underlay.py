"""Fullscreen Wayland test window. Record input delivered through the overlay."""
import os
from pathlib import Path

import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Gdk", "4.0")
from gi.repository import Gdk, Gtk

qa = Path(os.environ["BRIDGE_QA_DIR"])
assert Path(os.environ["XDG_RUNTIME_DIR"]) == qa / "run"


def record(line):
    with (qa / "events").open("a") as events:
        print(line, file=events)


def draw(area, cr, width, height):
    cr.set_source_rgb(.125, .25, .4)
    cr.paint()
    cr.set_source_rgb(.25, .38, .5)
    for x in range(0, width, 32):
        cr.rectangle(x, 0, 1, height)
    for y in range(0, height, 32):
        cr.rectangle(0, y, width, 1)
    cr.fill()


def activate(app):
    window = Gtk.ApplicationWindow(application=app, title="Fullscreen bridge test")
    area = Gtk.DrawingArea()
    area.set_draw_func(draw)
    click = Gtk.GestureClick()
    click.connect("pressed", lambda _, n, x, y: record(f"click {x:.0f} {y:.0f}"))
    click.connect("released", lambda _, n, x, y: record(f"release {x:.0f} {y:.0f}"))
    area.add_controller(click)
    keys = Gtk.EventControllerKey()
    keys.connect("key-pressed", lambda _, key, code, mods: record(f"key {Gdk.keyval_name(key)}"))
    window.add_controller(keys)
    window.connect("notify::is-active", lambda win, _: record(f"active {win.is_active()}"))
    window.set_child(area)
    window.fullscreen()
    window.present()


app = Gtk.Application(application_id="org.example.LayerShellBridgeTest")
app.connect("activate", activate)
app.run(None)
