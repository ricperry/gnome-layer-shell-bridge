#!/usr/bin/env python3
"""GTK window on the desktop display; a separate client owns each overlay."""
import json
import os
from pathlib import Path
import tempfile

import gi
gi.require_version("Gtk", "4.0")
from gi.repository import Gio, GLib, Gtk


DEFAULT_DISPLAY = "layer-shell-bridge-0"
OVERLAY = Path(__file__).resolve().parent.parent / "build" / "demo-overlay"


def settings_path():
    config = os.environ.get("XDG_CONFIG_HOME", "")
    base = Path(config) if config and Path(config).is_absolute() else Path.home() / ".config"
    return base / "gnome-layer-shell-bridge" / "demo.json"


class DemoWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="Layer-shell bridge demo")
        self.set_default_size(480, 360)
        self.counter = 0
        self.process = None
        self.save_source = 0
        self.timeout_source = 0
        self.closed = False
        self.config_path = settings_path()
        display = DEFAULT_DISPLAY
        self.output_name = ""
        self.output_names = [""]
        load_error = None
        try:
            saved = json.loads(self.config_path.read_text())
            if isinstance(saved, dict) and isinstance(saved.get("overlay_display"), str):
                display = saved["overlay_display"]
                self.output_name = saved.get("overlay_output", "") if isinstance(saved.get("overlay_output", ""), str) else ""
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as error:
            load_error = f"Could not read saved settings: {error}"

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        for edge in ("top", "bottom", "start", "end"):
            getattr(box, f"set_margin_{edge}")(24)
        self.set_child(box)
        heading = Gtk.Label(label="Overlay settings", xalign=0)
        heading.add_css_class("title-2")
        box.append(heading)
        desktop = Gtk.Label(label=f"Desktop display: {self.get_display().get_name()}",
                            xalign=0, selectable=True)
        box.append(desktop)

        settings = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        settings.add_css_class("card")
        label = Gtk.Label(label="_Overlay Wayland display", use_underline=True, xalign=0)
        self.display_entry = Gtk.Entry(text=display, hexpand=True)
        self.display_entry.set_placeholder_text(DEFAULT_DISPLAY)
        label.set_mnemonic_widget(self.display_entry)
        self.display_entry.set_tooltip_text("Wayland socket for overlays, under XDG_RUNTIME_DIR")
        settings.append(label)
        settings.append(self.display_entry)
        output_label = Gtk.Label(label="_Output", use_underline=True, xalign=0)
        self.output_model = Gtk.StringList.new(["Follow fullscreen application"])
        self.output_selector = Gtk.DropDown(model=self.output_model)
        self.output_selector.set_tooltip_text("Follow the focused fullscreen window; otherwise use the primary monitor. Choose a connector to keep the overlay on that output.")
        output_label.set_mnemonic_widget(self.output_selector)
        settings.append(output_label)
        settings.append(self.output_selector)
        self.output_selector.connect("notify::selected", self.output_changed)
        refresh = Gtk.Button(label="Refresh outputs")
        refresh.set_halign(Gtk.Align.START)
        refresh.connect("clicked", self.refresh_outputs)
        settings.append(refresh)
        hint = Gtk.Label(label="Saved automatically. This window stays on the desktop display.",
                         xalign=0, wrap=True)
        hint.add_css_class("dim-label")
        settings.append(hint)
        self.settings_label = Gtk.Label(xalign=0, wrap=True)
        self.settings_label.add_css_class("dim-label")
        self.settings_label.set_visible(False)
        settings.append(self.settings_label)
        box.append(settings)
        self.show_button = Gtk.Button(label="Show test message")
        self.show_button.add_css_class("suggested-action")
        self.show_button.set_halign(Gtk.Align.START)
        self.show_button.connect("clicked", self.send_test_message)
        box.append(self.show_button)
        controls = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        chat_button = Gtk.Button(label="Show chat")
        chat_button.connect("clicked", lambda _button: self.send_test_message(chat=True))
        controls.append(chat_button)
        mute_button = Gtk.Button(label="Show mute button")
        mute_button.connect("clicked", lambda _button: self.send_test_message(mute=True))
        controls.append(mute_button)
        stop_button = Gtk.Button(label="Dismiss overlay")
        stop_button.connect("clicked", self.dismiss_overlay)
        controls.append(stop_button)
        box.append(controls)
        access = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        ime_button = Gtk.Button(label="Chat with input method")
        ime_button.connect("clicked", lambda _button: self.send_test_message(chat=True, ime=True))
        access.append(ime_button)
        touch_button = Gtk.Button(label="Show touch control")
        touch_button.connect("clicked", lambda _button: self.send_test_message(touch=True))
        access.append(touch_button)
        box.append(access)
        self.status_label = Gtk.Label(label="Send a message to test the overlay. It disappears after three seconds.",
                                      xalign=0, wrap=True, selectable=True)
        box.append(self.status_label)
        if load_error:
            self.settings_label.set_text(load_error)
            self.settings_label.set_visible(True)
        self.display_entry.connect("changed", self.display_changed)
        self.display_entry.connect("activate", self.send_test_message)
        self.connect("close-request", self.close_demo)
        self.refresh_outputs()

    def output_changed(self, _selector, _property):
        selected = self.output_selector.get_selected()
        if selected < len(self.output_names):
            self.output_name = self.output_names[selected]
            self.display_changed(None)

    def refresh_outputs(self, _button=None):
        display = self.display_entry.get_text().strip()
        try:
            process = Gio.Subprocess.new([str(OVERLAY), "--display", display, "--list-outputs"],
                                         Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_PIPE)
        except GLib.Error:
            return
        chosen = self.output_name

        def finished(child, result):
            try:
                success, output, _errors = child.communicate_finish(result)
                if not success or not child.get_successful() or self.closed:
                    return
                names = [part.decode("utf-8") for part in output.get_data().split(b"\0") if part]
            except (GLib.Error, UnicodeError):
                return
            values = [""] + names
            labels = ["Follow fullscreen application"] + names
            if chosen and chosen not in names:
                values.append(chosen)
                labels.append(f"{chosen} (unavailable)")
            self.output_names = values
            self.output_model.splice(0, self.output_model.get_n_items(), labels)
            self.output_selector.set_selected(values.index(chosen) if chosen in values else 0)
            self.output_name = chosen

        process.communicate_async(None, None, finished)

    def display_changed(self, _entry):
        if self.save_source:
            GLib.source_remove(self.save_source)
        self.save_source = GLib.timeout_add(300, self.save_settings)

    def save_settings(self):
        if self.save_source:
            GLib.source_remove(self.save_source)
            self.save_source = 0
        temporary = None
        try:
            self.config_path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8",
                                             dir=self.config_path.parent,
                                             prefix=".demo-", delete=False) as output:
                temporary = output.name
                json.dump({"overlay_display": self.display_entry.get_text().strip(),
                           "overlay_output": self.output_name}, output)
                output.write("\n")
            os.replace(temporary, self.config_path)
            self.settings_label.set_visible(False)
        except OSError as error:
            self.settings_label.set_text(f"Could not save display setting: {error}")
            self.settings_label.set_visible(True)
        finally:
            if temporary:
                try:
                    os.unlink(temporary)
                except FileNotFoundError:
                    pass
                except OSError:
                    pass
        return GLib.SOURCE_REMOVE

    def stop_overlay(self):
        if self.timeout_source:
            GLib.source_remove(self.timeout_source)
            self.timeout_source = 0
        if self.process:
            self.process.force_exit()
            self.process = None

    def dismiss_overlay(self, _widget=None):
        self.stop_overlay()
        self.status_label.set_text("Overlay dismissed.")

    def send_test_message(self, _widget=None, mute=False, chat=False, ime=False, touch=False):
        if not mute and not chat and not touch:
            self.counter += 1
        number = self.counter
        self.stop_overlay()
        self.save_settings()
        display = self.display_entry.get_text().strip()
        if not display or "\0" in display:
            self.status_label.set_text("Enter an overlay Wayland display, then try again.")
            self.display_entry.grab_focus()
            return
        launcher = Gio.SubprocessLauncher.new(
            Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDERR_MERGE)
        launcher.unsetenv("WAYLAND_SOCKET")
        try:
            process = launcher.spawnv([str(OVERLAY), "--display", display] +
                                       (["--chat"] + (["--ime"] if ime else []) if chat else ["--touch"] if touch else ["--mute"] if mute else ["--counter", str(number)]) +
                                       (["--output", self.output_name] if self.output_name else []))
        except GLib.Error as error:
            self.status_label.set_text(f"Could not start overlay: {error.message}. Run make demo.")
            return
        self.process = process
        self.status_label.set_text(f"Connecting to {display} for " +
                                   ("chat…" if chat else "the touch control…" if touch else "the mute button…" if mute else f"test message #{number}…"))
        stream = Gio.DataInputStream.new(process.get_stdout_pipe())
        details = []
        state = {"ended": False, "eof": False}

        def report_completion():
            if not state["ended"] or not state["eof"]:
                return
            if self.process is not process or self.closed:
                return
            self.process = None
            if self.timeout_source:
                GLib.source_remove(self.timeout_source)
                self.timeout_source = 0
            if process.get_if_exited() and process.get_exit_status() == 0:
                self.status_label.set_text("Chat dismissed." if chat else "Mute button dismissed." if mute else
                    f"Test message #{number} dismissed. Send another to increment the counter.")
            elif details:
                self.status_label.set_text(details[-1])
            else:
                self.status_label.set_text("Could not show the overlay. Check the display and extension, then try again.")

        def read_line(source, result):
            try:
                line, _length = source.read_line_finish_utf8(result)
            except GLib.Error:
                state["eof"] = True
                report_completion()
                return
            if line is None:
                state["eof"] = True
                report_completion()
                return
            if self.process is process and not self.closed:
                if line in ("READY", "CHAT_READY", "TOUCH_READY"):
                    if self.timeout_source:
                        GLib.source_remove(self.timeout_source)
                    self.timeout_source = 0 if mute or chat or touch else GLib.timeout_add(4500, timed_out)
                    self.status_label.set_text(
                        "Switch to your app, press Super+F10 to type. Escape first cancels conversion, then returns." if ime else
                        "Switch to your app, press Super+F10 to type, then Escape to return." if chat else
                        "Tap the touch control once to toggle its demo mute state." if touch else
                        "Click Mute to toggle the demo state. Keyboard focus stays in your app. "
                        "Right-click for its menu. This demonstration does not change system audio." if mute else
                        f"Showing test message #{number} on {display}.")
                elif mute and line.startswith("MUTE "):
                    self.status_label.set_text("Demo muted." if line == "MUTE 1" else "Demo unmuted.")
                elif mute and line == "POPUP_OPEN":
                    self.status_label.set_text("Choose Mute/Unmute, or click outside to close the menu.")
                elif mute and line == "POPUP_DONE":
                    self.status_label.set_text("Menu closed. Right-click the mute button to reopen it.")
                elif mute and (line.startswith("ENTER ") or line.startswith("BUTTON ") or
                               line == "LEAVE" or line.startswith("SCROLL ") or line.startswith("POPUP_CONFIGURE ")):
                    pass
                else:
                    details.append(line)
                    del details[:-16]
                    self.status_label.set_text(line)
            source.read_line_async(GLib.PRIORITY_DEFAULT, None, read_line)

        def finished(child, result):
            try:
                child.wait_finish(result)
            except GLib.Error:
                return
            if self.process is not child or self.closed:
                return
            state["ended"] = True
            if self.timeout_source:
                GLib.source_remove(self.timeout_source)
                self.timeout_source = 0
            report_completion()

        def timed_out():
            self.timeout_source = 0
            if self.process is process:
                self.process = None
                process.force_exit()
                self.status_label.set_text(f"Overlay display '{display}' did not respond. Check the display, then try again.")
            return GLib.SOURCE_REMOVE

        stream.read_line_async(GLib.PRIORITY_DEFAULT, None, read_line)
        process.wait_async(None, finished)
        self.timeout_source = GLib.timeout_add(5000, timed_out)

    def close_demo(self, _window):
        self.closed = True
        self.stop_overlay()
        self.save_settings()
        return False


def main():
    app = Gtk.Application(application_id="org.example.LayerShellBridgeDemo",
                          flags=Gio.ApplicationFlags.NON_UNIQUE)
    app.connect("activate", lambda application: DemoWindow(application).present())
    app.run(None)


if __name__ == "__main__":
    main()
