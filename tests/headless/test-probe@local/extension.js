import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import * as Keyboard from 'resource:///org/gnome/shell/ui/status/keyboard.js';
import * as IBusManager from 'resource:///org/gnome/shell/misc/ibusManager.js';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

export default class Probe extends Extension {
    enable() {
        const dir = GLib.getenv('BRIDGE_QA_DIR');
        if (!dir || GLib.get_user_runtime_dir() !== dir + '/run')
            throw new Error('The probe requires its own private test runtime');
        const seat = global.stage.context.get_backend().get_default_seat();
        this._pointer = seat.create_virtual_device(Clutter.InputDeviceType.POINTER_DEVICE);
        this._keyboard = seat.create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        const next = Gio.File.new_for_path(dir + '/command');
        this._timer = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 50, () => {
            if (next.query_exists(null)) {
                const [, bytes] = GLib.file_get_contents(next.get_path());
                const cmd = new TextDecoder().decode(bytes);
                next.delete(null);
                this._run(dir, cmd).catch(error => console.error(error));
            }
            return GLib.SOURCE_CONTINUE;
        });
        GLib.file_set_contents(dir + '/ready', 'ready');
    }

    async _run(dir, cmd) {
        const now = () => GLib.get_monotonic_time();
        if (cmd === 'trace-touch') {
            this._trace = global.stage.connect('captured-event', (_stage, event) => {
                if ([Clutter.EventType.TOUCH_BEGIN, Clutter.EventType.TOUCH_UPDATE, Clutter.EventType.TOUCH_END,
                    Clutter.EventType.BUTTON_PRESS, Clutter.EventType.BUTTON_RELEASE].includes(event.type()))
                    console.log('QA_TOUCH ' + JSON.stringify({type: event.type(), time: event.get_time(), coords: event.get_coords(),
                        device: event.get_source_device()?.get_device_name(), emulated: event.is_pointer_emulated(), flags: event.get_flags()}));
                return Clutter.EVENT_PROPAGATE;
            });
        } else if (cmd.startsWith('touch-down:') || cmd.startsWith('touch-move:') || cmd.startsWith('touch-up:')) {
            const [action, slot, x, y] = cmd.split(':');
            this._touch ??= global.stage.context.get_backend().get_default_seat().create_virtual_device(Clutter.InputDeviceType.TOUCHSCREEN_DEVICE);
            if (action === 'touch-down') this._touch.notify_touch_down(now(), Number(slot), Number(x), Number(y));
            else if (action === 'touch-move') this._touch.notify_touch_motion(now(), Number(slot), Number(x), Number(y));
            else if (action === 'touch-up') this._touch.notify_touch_up(now(), Number(slot));
        } else if (cmd === 'ime-query') {
            const popup = IBusManager.getIBusManager()._candidatePopup;
            GLib.file_set_contents(dir + '/ime-query.json', JSON.stringify({visible: popup.visible,
                candidates: popup._candidateArea.visible, caret: [popup._dummyCursor.x, popup._dummyCursor.y]}));
        } else if (cmd === 'move-text') {
            const bridge = Main.extensionManager.lookup('layer-shell-bridge@local').stateObj;
            const actor = [...bridge._actors.values()].find(a => a.textState?.enabled);
            actor.setGeometry(actor.x + 80, actor.y + 50, actor.width, actor.height);
        } else if (cmd === 'touch-cancel') {
            const bridge = Main.extensionManager.lookup('layer-shell-bridge@local').stateObj;
            for (const actor of bridge._actors.values()) bridge._touch.cancel(actor);
        } else if (cmd === 'late-popup-ready') {
            const bridge = Main.extensionManager.lookup('layer-shell-bridge@local').stateObj;
            const actor = bridge._keyboard._popupActor;
            if (!actor) throw Error('No real grabbing popup for readiness retry');
            bridge._keyboard._popupActor = null;
            bridge._keyboard.close();
            actor.keyboardReady = false;
            bridge._keyboard.popup(actor);
            bridge._keyboard.state(actor, actor.keyboardGeneration, actor.keyboardLayouts, 2, true, actor.keyboardLayoutNames);
            if (bridge._keyboard._actor !== actor) throw Error('Late-ready popup did not activate');
        } else if (cmd === 'chat-hotkey') {
            this._keyboard.notify_keyval(now(), Clutter.KEY_Super_L, Clutter.KeyState.PRESSED);
            this._keyboard.notify_keyval(now(), Clutter.KEY_F10, Clutter.KeyState.PRESSED);
            this._keyboard.notify_keyval(now(), Clutter.KEY_F10, Clutter.KeyState.RELEASED);
            this._keyboard.notify_keyval(now(), Clutter.KEY_Super_L, Clutter.KeyState.RELEASED);
        } else if (cmd.startsWith('key-down:') || cmd.startsWith('key-up:') || cmd.startsWith('key-tap:')) {
            const [action, name] = cmd.split(':');
            if (action !== 'key-up') this._keyboard.notify_keyval(now(), Clutter['KEY_' + name], Clutter.KeyState.PRESSED);
            if (action !== 'key-down') this._keyboard.notify_keyval(now(), Clutter['KEY_' + name], Clutter.KeyState.RELEASED);
        } else if (cmd.startsWith('key-code:')) {
            const code = Number(cmd.split(':')[1]);
            this._keyboard.notify_key(now(), code, Clutter.KeyState.PRESSED);
            this._keyboard.notify_key(now(), code, Clutter.KeyState.RELEASED);
        } else if (cmd.startsWith('layout:')) {
            Keyboard.getInputSourceManager().inputSources[Number(cmd.split(':')[1])].activate(false);
        } else if (cmd.startsWith('activate:')) {
            const window = global.get_window_actors().map(a => a.meta_window).find(w => w.get_title() === cmd.slice(9));
            window?.activate(global.get_current_time());
        } else if (cmd === 'keyboard-state') {
            GLib.file_set_contents(dir + '/keyboard-state.json', JSON.stringify({
                focus: global.display.focus_window?.get_title(), modal: Main.modalCount,
                stage: global.stage.get_key_focus()?.surfaceId ?? 0,
            }));
        } else if (cmd === 'bridge-presentation-state') {
            const bridge = Main.extensionManager.lookup('layer-shell-bridge@local')?.stateObj;
            const actors = [...bridge?._actors?.values() ?? []];
            const window = global.display.focus_window;
            GLib.file_set_contents(dir + '/bridge-presentation-state.json', JSON.stringify({
                held: bridge?._presentation?._held ?? false,
                actors: actors.length, images: actors.filter(actor => actor._pixels && actor.is_mapped()).length,
                focus: window?.get_title(), fullscreen: window?.is_fullscreen(),
                modal: Main.modalCount, stage: global.stage.get_key_focus()?.surfaceId ?? 0,
            }));
        } else if (cmd.startsWith('window-monitor:')) {
            global.display.focus_window?.move_to_monitor(Number(cmd.split(':')[1]));
        } else if (cmd === 'unfullscreen') {
            global.display.focus_window?.unmake_fullscreen();
        } else if (cmd === 'fullscreen') {
            global.display.focus_window?.make_fullscreen();
        } else if (cmd.startsWith('monitor-shot:')) {
            const name = cmd.slice(13);
            const actors = [];
            const visit = actor => {
                if (actor.surfaceId)
                    actors.push({id: actor.surfaceId, x: actor.x, y: actor.y,
                        width: actor.width, height: actor.height,
                        pixels: actor._pixels, source: actor._source});
                for (const child of actor.get_children())
                    visit(child);
            };
            visit(global.stage);
            const monitors = Main.layoutManager.monitors.map(m => ({
                index: m.index, x: m.x, y: m.y, width: m.width, height: m.height,
                scale: global.display.get_monitor_scale(m.index),
            }));
            const win = global.display.focus_window;
            GLib.file_set_contents(dir + '/' + name + '.json', JSON.stringify({actors, monitors,
                primary: Main.layoutManager.primaryIndex,
                focus: [win?.get_title(), win?.get_monitor(), win?.is_fullscreen()]}));
            for (const m of monitors) {
                const stream = Gio.File.new_for_path(`${dir}/${name}-${m.index}.png`).replace(null,
                    false, Gio.FileCreateFlags.REPLACE_DESTINATION, null);
                try {
                    await new Shell.Screenshot().screenshot_area(m.x, m.y, m.width, m.height, stream);
                } finally {
                    stream.close(null);
                }
            }
        } else if (cmd.startsWith('move:')) {
            const [, x, y] = cmd.split(':').map(Number);
            this._pointer.notify_absolute_motion(now(), x, y);
            await new Promise(resolve => GLib.timeout_add(GLib.PRIORITY_DEFAULT, 80, () => {
                resolve();
                return GLib.SOURCE_REMOVE;
            }));
        } else if (cmd === 'secondary') {
            this._pointer.notify_button(now(), 3, Clutter.ButtonState.PRESSED);
            this._pointer.notify_button(now(), 3, Clutter.ButtonState.RELEASED);
        } else if (['press', 'release', 'click'].includes(cmd)) {
            if (cmd !== 'release')
                this._pointer.notify_button(now(), 1, Clutter.ButtonState.PRESSED);
            if (cmd !== 'press')
                this._pointer.notify_button(now(), 1, Clutter.ButtonState.RELEASED);
        } else if (cmd === 'key') {
            this._keyboard.notify_keyval(now(), Clutter.KEY_j, Clutter.KeyState.PRESSED);
            this._keyboard.notify_keyval(now(), Clutter.KEY_j, Clutter.KeyState.RELEASED);
        } else if (cmd === 'scroll') {
            this._pointer.notify_discrete_scroll(now(), Clutter.ScrollDirection.DOWN,
                Clutter.ScrollSource.WHEEL);
        } else if (cmd === 'smooth-scroll') {
            this._pointer.notify_scroll_continuous(now(), 0, 3.5,
                Clutter.ScrollSource.FINGER, Clutter.ScrollFinishFlags.NONE);
        } else if (cmd === 'dismiss') {
            Main.overview.hide();
        } else if (cmd === 'aim') {
            const seat = global.stage.context.get_backend().get_default_seat();
            const positions = [];
            for (let i = 0; i < 6; i++) {
                const [x, y] = global.get_pointer();
                positions.push([x, y]);
                if (x === 512 && y === 384)
                    break;
                if (i === 0)
                    seat.warp_pointer(512, 384);
                else
                    this._pointer.notify_relative_motion(now(), 512 - x, 384 - y);
                await new Promise(resolve => GLib.timeout_add(GLib.PRIORITY_DEFAULT, 100, () => {
                    resolve();
                    return GLib.SOURCE_REMOVE;
                }));
            }
            console.log('QA virtual pointer ' + JSON.stringify(positions));
        } else if (cmd === 'input') {
            this._pointer.notify_button(now(), 1, Clutter.ButtonState.PRESSED);
            this._pointer.notify_button(now(), 1, Clutter.ButtonState.RELEASED);
            this._keyboard.notify_keyval(now(), Clutter.KEY_j, Clutter.KeyState.PRESSED);
            this._keyboard.notify_keyval(now(), Clutter.KEY_j, Clutter.KeyState.RELEASED);
        } else if (cmd.startsWith('shot:') || ['baseline', 'overlay', 'update', 'after-setting', 'after-disable', 'reenabled', 'after-exit'].includes(cmd)) {
            const name = cmd.startsWith('shot:') ? cmd.slice(5) : cmd;
            const win = global.display.focus_window;
            const file = Gio.File.new_for_path(dir + '/' + name + '.png');
            const stream = file.replace(null, false, Gio.FileCreateFlags.REPLACE_DESTINATION, null);
            try {
                await new Shell.Screenshot().screenshot(false, stream);
            } finally {
                stream.close(null);
            }
            GLib.file_set_contents(dir + '/' + name + '.focus',
                JSON.stringify([win?.get_title(), win?.is_fullscreen(), Main.overview.visible]));
        }
        GLib.file_set_contents(dir + '/done', cmd);
    }

    disable() {
        if (this._trace) global.stage.disconnect(this._trace);
        GLib.Source.remove(this._timer);
        this._keyboard = null;
        this._pointer = null;
    }
}
