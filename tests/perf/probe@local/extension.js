import System from 'system';
import {Driver} from './drivers.js';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Shell from 'gi://Shell';
import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

// A file monitor keeps the measurement fixture itself idle between commands.
export default class PerfProbe extends Extension {
    enable() {
        this._qaDir = GLib.getenv('BRIDGE_QA_DIR');
        if (!this._qaDir || GLib.get_user_runtime_dir() !== this._qaDir + '/run')
            throw new Error('Performance probe requires private runtime');
        this.driver = new Driver(GLib.getenv('BRIDGE_PERF_SCENARIO'));
        this.frames = [];
        this.signal = global.stage.connect('after-paint', () => {
            if (this.recording)
                this.frames.push(GLib.get_monotonic_time());
        });
        this.monitor = Gio.File.new_for_path(this._qaDir).monitor_directory(Gio.FileMonitorFlags.NONE, null);
        this.monitor.connect('changed', (_monitor, file) => {
            if (file.get_basename() !== 'command' || !file.query_exists(null))
                return;
            const [, bytes] = GLib.file_get_contents(file.get_path());
            file.delete(null);
            this.run(new TextDecoder().decode(bytes)).catch(error => {
                GLib.file_set_contents(this._qaDir + '/error', String(error.stack ?? error));
            });
        });
        GLib.file_set_contents(this._qaDir + '/ready', 'ready');
    }

    async run(command) {
        if (command === 'dismiss')
            Main.overview.hide();
        else if (command.startsWith('delay:'))
            globalThis.p8DelayMs = Number(command.split(':')[1]);
        else if (command === 'aim')
            await this.driver.aim();
        else if (command === 'open-chat')
            this.driver.openChat();
        else if (command === 'start') {
            this.frames = [];
            this.recording = true;
            this.driver.start();
        } else if (command === 'stop') {
            this.recording = false;
            GLib.file_set_contents(this._qaDir + '/input.json', JSON.stringify(this.driver.stop()));
            GLib.file_set_contents(this._qaDir + '/frames.json', JSON.stringify(this.frames));
        } else if (command === 'inventory' || command === 'collect') {
            if (command === 'collect')
                System.gc();
            const bridge = Main.extensionManager.lookup('layer-shell-bridge@local').stateObj;
            const p = bridge._pointer;
            const visible = global.stage.get_children().length;
            const state = {actors:bridge._actors?.size ?? 0, cursor:p?._cursorImages?.size ?? 0,
                buttons:p?._buttons?.size ?? 0, queued:p?._writer?.queue?.length ?? p?._queue?.length ?? 0,
                writerActive:Boolean(p?._writer?.writing),
                writerBytes:p?._writer?.activeBytes?.length ?? 0,
                touchContacts:bridge._touch?.contacts?.size ?? 0, touchDevices:bridge._touch?.devices?.size ?? 0,
                touchRecent:bridge._touch?.recent?.size ?? 0, touchPassthrough:bridge._touch?.passthrough?.size ?? 0,
                touchCapture:Boolean(bridge._touch?.signal), touchFilter:Boolean(bridge._touch?.filter),
                textFocus:Boolean(bridge._keyboard?._text?.focus), textIdle:Boolean(bridge._keyboard?._text?.idle),
                grabbed:Boolean(p?._grab), hovered:Boolean(p?._hover), capture:Boolean(p?._capture),
                stageChildren:visible, uiChildren:Main.uiGroup?.get_n_children() ?? null,
                menuDepth:p?._menuActors?.length ?? 0, heldKeys:bridge._keyboard?._keys?.size ?? 0,
                keyboardFocus:Boolean(bridge._keyboard?._actor), paintRequests:bridge._paint?._pending?.size ?? 0,
                paintListener:Boolean(bridge._paint?._signal),
                bufferedBytes:bridge._stream?.get_available?.() ?? null};
            GLib.file_set_contents(this._qaDir+'/inventory.json', JSON.stringify(state));
        } else if (command === 'screenshot') {
            const stream = Gio.File.new_for_path(this._qaDir + '/screenshot.png').replace(null, false,
                Gio.FileCreateFlags.REPLACE_DESTINATION, null);
            const begin = GLib.get_monotonic_time();
            try {
                await new Shell.Screenshot().screenshot(false, stream);
                GLib.file_set_contents(this._qaDir + '/capture-window.json',
                    JSON.stringify([begin, GLib.get_monotonic_time()]));
            } finally {
                stream.close(null);
            }
        }
        GLib.file_set_contents(this._qaDir + '/done', command);
    }

    disable() {
        this.driver.destroy();
        this.monitor.cancel();
        global.stage.disconnect(this.signal);
    }
}
