"""Authored native counterparts to the overlay workload in a private display."""

import os
from pathlib import Path
import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gtk, Gdk  # noqa: E402

qa = Path(os.environ["BRIDGE_QA_DIR"])
assert Path(os.environ["XDG_RUNTIME_DIR"]) == qa / "run"
scenario = os.environ.get("BRIDGE_PERF_SCENARIO", "passive")
phase = 0
message = ""


def draw(area, cr, width, height):
    cr.set_source_rgb(0.125, 0.25, 0.4)
    cr.paint()
    cr.set_source_rgb(0.25, 0.5, 0.7)
    cr.rectangle(phase % max(1, width - 80), 100, 80, 80)
    cr.fill()
    if message:
        cr.move_to(400, 384)
        cr.set_source_rgb(1, 1, 1)
        cr.set_font_size(26)
        cr.show_text(message)


def tick(area, clock):
    global phase
    phase += 4
    area.queue_draw()
    return True


def activate(app):
    window = Gtk.ApplicationWindow(
        application=app, title="Fullscreen performance workload"
    )
    area = Gtk.DrawingArea()
    area.set_draw_func(draw)
    if os.environ.get("BRIDGE_PERF_ANIMATE") == "1":
        area.add_tick_callback(tick)
    child = area
    if scenario == "keyboard":

        def pressed(ctrl, key, code, mods):
            global message
            if key == Gdk.KEY_a:
                message += "a"
            elif key == Gdk.KEY_BackSpace:
                message = message[:-1]
            else:
                return False
            print(f"KEY {key} {message}", flush=True)
            area.queue_draw()
            return True

        keyboard = Gtk.EventControllerKey()
        keyboard.connect("key-pressed", pressed)
        window.add_controller(keyboard)
    elif scenario == "popup":
        menu = Gtk.Popover()
        menu.set_parent(area)
        menu.set_child(Gtk.Button(label="Mute"))

        def popup(gesture, count, x, y):
            rect = Gdk.Rectangle()
            rect.x, rect.y, rect.width, rect.height = int(x), int(y), 1, 1
            menu.set_pointing_to(rect)
            menu.popup()
            print("NATIVE_POPUP_OPEN", flush=True)

        gesture = Gtk.GestureClick.new()
        gesture.set_button(3)
        gesture.connect("pressed", popup)
        menu.connect("closed", lambda *args: print("NATIVE_POPUP_DONE", flush=True))
        area.add_controller(gesture)
    elif scenario == "touch":
        gesture = Gtk.GestureClick.new()
        gesture.set_touch_only(True)
        gesture.connect("released", lambda *args: print("TOUCH TAP", flush=True))
        area.add_controller(gesture)
    elif scenario == "ime":
        child = Gtk.Overlay()
        child.set_child(area)
        entry = Gtk.Entry()
        entry.set_placeholder_text("Compose")
        entry.set_halign(Gtk.Align.CENTER)
        entry.set_valign(Gtk.Align.CENTER)
        entry.connect(
            "changed",
            lambda field: print("NATIVE_COMMIT", field.get_text(), flush=True),
        )
        child.add_overlay(entry)
    # Pointer native baseline intentionally draws only: its original fixture
    # measured delivery overhead against fullscreen animation, with no toggle UI.
    window.set_child(child)
    window.fullscreen()
    window.present()
    if scenario == "ime":
        entry.grab_focus()
    (qa / "underlay-ready").write_text("ready")


app = Gtk.Application(application_id="org.example.BridgePerformance")
app.connect("activate", activate)
app.run(None)
