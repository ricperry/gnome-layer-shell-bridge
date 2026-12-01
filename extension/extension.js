import Clutter from 'gi://Clutter';
import Cogl from 'gi://Cogl';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import St from 'gi://St';
import Mtk from 'gi://Mtk';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {getDisplayName, validateDisplayName} from './displayName.js';
import {PointerBridge, SurfaceActor} from './input.js';
import {Record} from './protocol.js';
import {KeyboardBridge} from './keyboard.js';
import {TouchBridge} from './touch.js';
import {PaintPacer} from './paint.js';
import {OverlayPresentation} from './presentation.js';

const HEADER_SIZE = 40;
const MAX_BYTES = 16 * 1024 * 1024;

export default class LayerShellBridge extends Extension {
    enable() {
        this._actors = new Map();
        this._enabled = true;
        this._generation ??= 0;
        // Read once per enable, including when a monitor change restarts the helper.
        this._displayName = getDisplayName(this.getSettings());
        this._monitorSignal = Main.layoutManager.connect('monitors-changed', () => this._start());
        this._focusSignal = global.display.connect('notify::focus-window', () => this._watchFocus());
        this._watchFocus();
        this._start();
    }

    async _start() {
        const stopped = this._stop();
        const generation = this._generation;
        await stopped;
        if (!this._enabled || generation !== this._generation)
            return;
        const monitor = Main.layoutManager.primaryMonitor;
        if (!monitor)
            return;
        const manager = global.backend.get_monitor_manager();
        this._outputs = manager.get_monitors().filter(m => m.is_active()).map(m => {
            const name = m.get_connector();
            const index = manager.get_monitor_for_connector(name);
            const geometry = Main.layoutManager.monitors[index];
            if (!geometry)
                return null;
            const scale = global.display.get_monitor_scale(index);
            const [ok, pw, ph] = global.stage.get_capture_final_size(new Mtk.Rectangle({
                x: geometry.x, y: geometry.y, width: geometry.width, height: geometry.height,
            }));
            return {name, index, ...geometry, scale120: Math.round(scale * 120),
                pw: ok ? pw : Math.round(geometry.width * scale),
                ph: ok ? ph : Math.round(geometry.height * scale)};
        }).filter(Boolean);
        if (!this._outputs.length)
            return;
        const launcher = new Gio.SubprocessLauncher({flags: Gio.SubprocessFlags.STDOUT_PIPE | Gio.SubprocessFlags.STDIN_PIPE});
        // A separately named private server; never replace Mutter's WAYLAND_DISPLAY.
        const socket = this._displayName;
        const error = validateDisplayName(socket, false);
        if (error) {
            console.error(`Layer shell bridge: ${error}`);
            return;
        }
        const argv = [GLib.build_filenamev([this.path, 'bridge-helper']), '--socket', socket, '--interactive'];
        const hostDisplay = GLib.getenv('WAYLAND_DISPLAY');
        if (hostDisplay && hostDisplay !== socket)
            argv.push('--host-display', hostDisplay);
        for (const output of this._outputs)
            argv.push('--output', output.name, `${output.x}`, `${output.y}`, `${output.width}`,
                `${output.height}`, `${output.pw}`, `${output.ph}`, `${output.scale120}`);
        argv.push('--default-output', this._defaultOutput().name);
        this._cancel = new Gio.Cancellable();
        try {
            this._presentation = new OverlayPresentation(global.compositor, global.stage, this._outputs);
            this._process = launcher.spawnv(argv);
            this._stream = Gio.BufferedInputStream.new_sized(this._process.get_stdout_pipe(), 4096);
            this._pointer = new PointerBridge(this._process.get_stdin_pipe(), this._cancel, error => {
                if (this._generation !== generation)
                    return;
                console.error(`Layer shell bridge: input failed: ${error.message}`);
                this._stop();
            });
            this._paint = new PaintPacer(this._pointer);
            this._selectOutput();
            this._keyboard = new KeyboardBridge(this._pointer, this._actors, this.getSettings(), () => this._selectOutput());
            this._touch = new TouchBridge(this._pointer, this._actors);
            console.log(`Layer shell bridge: starting private display ${socket}`);
            this._exitPromise = new Promise(resolve => {
                this._process.wait_async(null, (process, result) => {
                    try {
                        process.wait_finish(result);
                        if (this._generation === generation) {
                            console.log('Layer shell bridge: helper exited');
                            this._process = null;
                            this._stop();
                        }
                    } catch (error) {
                        console.error(`Layer shell bridge: wait failed: ${error.message}`);
                    }
                    resolve();
                });
            });
            this._readFrames(generation).catch(error => {
                if (this._generation !== generation)
                    return;
                console.error(`Layer shell bridge: stream failed: ${error.message}`);
                this._stop();
            });
        } catch (error) {
            console.error(`Layer shell bridge: start failed: ${error.message}`);
            this._stop();
        }
    }

    _watchFocus() {
        if (this._focusWindow) {
            for (const signal of this._windowSignals ?? [])
                this._focusWindow.disconnect(signal);
        }
        this._focusWindow = global.display.focus_window ?? this._keyboard?.focusWindow;
        this._windowSignals = [];
        if (this._focusWindow) {
            for (const signal of ['notify::main-monitor', 'notify::fullscreen'])
                this._windowSignals.push(this._focusWindow.connect(signal, () => this._selectOutput()));
        }
        this._selectOutput();
    }

    _defaultOutput() {
        const window = global.display.focus_window ?? this._keyboard?.focusWindow;
        const index = window?.is_fullscreen() ? window.get_monitor() : Main.layoutManager.primaryIndex;
        return this._outputs.find(output => output.index === index) ??
            this._outputs.find(output => output.index === Main.layoutManager.primaryIndex) ?? this._outputs[0];
    }

    _selectOutput() {
        if (!this._pointer || !this._outputs?.length)
            return;
        const index = this._outputs.indexOf(this._defaultOutput());
        if (index !== this._selectedOutput) {
            this._pointer.selectOutput(index);
            this._selectedOutput = index;
        }
    }

    async _readExact(length, generation, pixels = false, allowEof = false) {
        if (!length)
            return new Uint8Array(0);
        const stream = this._stream;
        const cancel = this._cancel;
        if (allowEof && !this._actors.size)
            stream.set_buffer_size(4096); // GLib preserves any already-buffered tail.
        if (length + HEADER_SIZE > stream.get_buffer_size())
            stream.set_buffer_size(length + HEADER_SIZE);
        while (stream.get_available() < length) {
            const count = await new Promise((resolve, reject) => {
                stream.fill_async(-1, GLib.PRIORITY_DEFAULT, cancel, (source, result) => {
                    try {
                        resolve(source.fill_finish(result));
                    } catch (error) {
                        reject(error);
                    }
                });
            });
            if (generation !== this._generation)
                throw new Error('stale helper stream');
            if (!count) {
                if (allowEof && !stream.get_available())
                    return null;
                throw new Error('truncated helper record');
            }
        }
        if (pixels) {
            const data = stream.peek_buffer().subarray(0, length);
            stream.skip(length, cancel); // Cannot block: complete payload is buffered.
            return data;
        }
        return stream.read_bytes(length, cancel).get_data();
    }

    async _readFrames(generation) {
        while (generation === this._generation) {
            const header = await this._readExact(HEADER_SIZE, generation, false, true);
            if (header === null) {
                this._stop();
                return;
            }
            if (header[0] !== 76 || header[1] !== 83 || header[2] !== 66 || header[3] !== 50)
                throw new Error('invalid frame magic');
            const view = new DataView(header.buffer, header.byteOffset, header.byteLength);
            const id = view.getUint32(4, true);
            const x = view.getInt32(8, true);
            const y = view.getInt32(12, true);
            const pw = view.getUint32(16, true);
            const ph = view.getUint32(20, true);
            const width = view.getUint32(24, true);
            const height = view.getUint32(28, true);
            const length = view.getUint32(32, true);
            const flags = view.getUint32(36, true);
            if (flags === Record.TEXT) {
                if (length < 29 || length > 4029 || ph > 7 || width > 1023 || height > 13)
                    throw Error('invalid text state');
                const actor = this._actors.get(id), data = await this._readExact(length, generation);
                if (!actor) continue;
                const v = new DataView(data.buffer, data.byteOffset, data.byteLength);
                if (data.at(-1) !== 0) throw Error('unterminated text state');
                const text = new TextDecoder('utf-8', {fatal: true}).decode(data.subarray(28, -1));
                const cursor = v.getInt32(0, true), anchor = v.getInt32(4, true), raw = data.subarray(28, -1);
                if ([cursor, anchor].some(n => n < 0 || n > raw.length || n < raw.length && (raw[n] & 0xc0) === 0x80))
                    throw Error('invalid text offsets');
                this._keyboard.textState(actor, {id: x >>> 0, epoch: y >>> 0, serial: pw,
                    enabled: !!(ph & 1), surrounding: !!(ph & 2), hasRect: !!(ph & 4), hints: width, purpose: height,
                    text, cursor, anchor, cause: v.getUint32(24, true), rect: Array.from({length: 4}, (_, i) => v.getInt32(8 + 4 * i, true))});
                continue;
            }
            if (flags === Record.TOUCH) {
                if (length < 12 || length > 12 + 2048 * 16 || ph > 1 || width > 4096 || height > 4096)
                    throw Error('invalid touch state');
                const data = await this._readExact(length, generation), actor = this._getActor(id);
                actor.setGeometry(x, y, width, height);
                this._touch.state(actor, pw, ph === 1, data);
                continue;
            }
            if (flags === Record.PAINT) {
                if (length || !pw || !this._actors.has(id))
                    throw new Error('invalid paint request');
                this._paint.request(this._actors.get(id), pw);
                continue;
            }
            if (flags === Record.PATCH) {
                const actor = this._actors.get(id);
                if (!actor || !width || !height || !pw || !ph || pw > 4096 || ph > 4096 ||
                    x < 0 || y < 0 || x + width > pw || y + height > ph ||
                    length !== width * height * 4 || length > 256 * 1024 ||
                    actor._pixels?.[0] !== pw || actor._pixels?.[1] !== ph)
                    throw new Error('invalid image patch');
                const pixels = await this._readExact(length, generation, true);
                const content = actor._image.content;
                if (!content.get_texture().set_region(0, 0, x, y, width, height, width, height,
                    Cogl.PixelFormat.RGBA_8888_PRE, width * 4, pixels))
                    throw new Error('image patch upload failed');
                content.invalidate();
                continue;
            }
            if (flags === Record.POPUP_GRAB) {
                if (length > 256 || length % 4 || (!id && length))
                    throw new Error('invalid popup ownership');
                const bytes = await this._readExact(length, generation);
                const data = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
                const actors = [];
                for (let i = 0; i < length; i += 4) {
                    const actor = this._actors.get(data.getUint32(i, true));
                    if (!actor)
                        throw new Error('popup references an absent surface');
                    actor.popupRoot = x;
                    actors.push(actor);
                }
                const top = id ? this._actors.get(id) : null;
                if (id && !top)
                    throw new Error('popup grab target is absent');
                this._pointer.popupGrab(top, actors);
                this._keyboard.popup(top);
                this._touch.popup(top, actors);
                continue;
            }
            if (flags === 6) {
                if ((width !== 0 && width !== 2) || height > 1 || ph > 32 || length > 4096)
                    throw new Error('invalid keyboard state');
                const names = length ? new TextDecoder('utf-8', {fatal: true}).decode(await this._readExact(length, generation)).split('\0').slice(0, -1) : [];
                if (names.length !== ph)
                    throw new Error('invalid keyboard layout names');
                this._keyboard.state(this._getActor(id), pw, ph, width, height === 1, names);
                continue;
            }
            if (flags === 1 && length === 0) {
                this._removeActor(id);
                continue;
            }
            if (flags === 4 && !length) {
                this._pointer.cursorControl(id, pw, x, y);
                continue;
            }
            if (flags === 5) {
                if (length !== 16 || !pw || !ph || pw > 4096 || ph > 4096 ||
                    !width || !height || width > 4096 || height > 4096)
                    throw new Error('invalid viewport metadata');
                const source = await this._readExact(length, generation);
                const data = new DataView(source.buffer, source.byteOffset, source.byteLength);
                const rect = Array.from({length: 4}, (_, i) => data.getInt32(i * 4, true) / 256);
                if (rect[0] < 0 || rect[1] < 0 || rect[2] <= 0 || rect[3] <= 0 ||
                    rect[0] + rect[2] > pw || rect[1] + rect[3] > ph)
                    throw new Error('invalid viewport source');
                const actor = this._getActor(id);
                actor.setGeometry(x, y, width, height);
                actor.setViewport(rect);
                continue;
            }
            if (flags === 2) {
                if (length < 16 || length > 16 + 2048 * 16 || width > 4096 || height > 4096)
                    throw new Error('invalid surface state');
                const state = await this._readExact(length, generation);
                const actor = this._getActor(id);
                actor.setGeometry(x, y, width, height);
                this._pointer.applyState(actor, state);
                continue;
            }
            if (flags === 3 && !length && !pw && !ph) {
                this._pointer.cursorImage(id, null, 0, 0, 0);
                continue;
            }
            if ((flags !== 0 && flags !== 3) || !pw || !ph || pw > 4096 || ph > 4096 || !width || !height ||
                width > 4096 || height > 4096 || length !== pw * ph * 4 || length > MAX_BYTES)
                throw new Error('invalid frame dimensions');
            const pixels = await this._readExact(length, generation, true);
            const actor = flags === Record.IMAGE ? this._getActor(id) : null;
            const content = actor?._image.content ?? new St.ImageContent({preferred_width: pw, preferred_height: ph});
            const sameSize = actor?._pixels?.[0] === pw && actor?._pixels?.[1] === ph;
            const context = global.stage.context.get_backend().get_cogl_context();
            if (sameSize) {
                if (!content.get_texture().set_data(Cogl.PixelFormat.RGBA_8888_PRE, pw * 4, pixels, 0))
                    throw new Error('texture update failed');
                content.invalidate();
            } else {
                content.set_preferred_width(pw);
                content.set_preferred_height(ph);
                content.set_data(context, pixels, Cogl.PixelFormat.RGBA_8888_PRE, pw, ph, pw * 4);
            }
            if (flags === Record.CURSOR_IMAGE) {
                this._pointer.cursorImage(id, content, width, height, length);
                continue;
            }
            const firstImage = !actor._pixels;
            if (!sameSize)
                actor.setImage(content, pw, ph);
            if (actor.x !== x || actor.y !== y || actor.width !== width || actor.height !== height)
                actor.setGeometry(x, y, width, height);
            if (firstImage)
                this._presentation.update();
        }
    }

    _getActor(id) {
        let actor = this._actors.get(id);
        if (!actor) {
            if (this._actors.size >= 64)
                throw new Error('surface limit exceeded');
            actor = new SurfaceActor();
            Main.layoutManager.addTopChrome(actor);
            const panel = global.compositor.get_input_panel_group();
            if (panel.get_parent() === actor.get_parent())
                actor.get_parent().set_child_below_sibling(actor, panel);
            this._actors.set(id, actor);
            this._presentation.add(actor);
            actor.connect('destroy', () => {
                actor.bridgeDestroyed = true;
                this._keyboard?.remove(actor);
                this._touch?.remove(actor);
                this._actors?.delete(id);
                this._pointer?.removeActor(actor, id);
            });
            this._pointer.addActor(actor, id);
        }
        return actor;
    }

    _removeActor(id) {
        this._presentation?.remove(this._actors.get(id));
        this._paint?.remove(id);
        const actor = this._actors.get(id);
        this._keyboard?.remove(actor);
                this._touch?.remove(actor);
        this._pointer?.removeActor(actor, id);
        if (!actor)
            return;
        Main.layoutManager.removeChrome(actor);
        actor.destroy();
        this._actors.delete(id);
    }

    _stop() {
        this._generation++;
        // Balance our compositor reference before input/actor cleanup callbacks.
        this._presentation?.destroy();
        this._presentation = null;
        this._paint?.destroy();
        this._paint = null;
        this._keyboard?.destroy();
        this._keyboard = null;
        this._touch?.destroy();
        this._touch = null;
        this._cancel?.cancel();
        this._cancel = null;
        const stopped = this._exitPromise ?? Promise.resolve();
        if (this._process) {
            // SIGTERM is handled by libwayland's event loop: closes clients and unlinks socket.
            this._process.send_signal(15);
            this._process = null;
        }
        this._stream = null;
        this._pointer?.destroy();
        this._pointer = null;
        this._selectedOutput = null;
        if (this._actors) {
            for (const id of this._actors.keys())
                this._removeActor(id);
        }
        return stopped;
    }

    disable() {
        this._enabled = false;
        Main.layoutManager.disconnect(this._monitorSignal);
        global.display.disconnect(this._focusSignal);
        if (this._focusWindow) {
            for (const signal of this._windowSignals)
                this._focusWindow.disconnect(signal);
        }
        this._focusWindow = null;
        this._windowSignals = [];
        this._monitorSignal = null;
        this._stop();
        this._actors = null;
        this._monitor = null;
        this._displayName = null;
    }
}
