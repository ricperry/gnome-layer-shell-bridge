import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';

import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {Command} from './protocol.js';
import {InputWriter} from './writer.js';

// Pick only the committed region. A transparent pixel can still accept input;
// pixels outside this region must never mask the native window underneath.
export const SurfaceActor = GObject.registerClass(class SurfaceActor extends Clutter.Actor {
    _init() {
        super._init({reactive: false});
        this.inputRects = [];
        this.revision = 0;
        this.surfaceId = 0;
        this.bridgeDestroyed = false;
        this._image = new Clutter.Actor({reactive: false});
        this.add_child(this._image);
        this.set_clip_to_allocation(true);
        this.set_cursor_type(Clutter.CursorType.DEFAULT);
    }

    setImage(content, pixelWidth, pixelHeight) {
        this._image.set_content(content);
        this._pixels = [pixelWidth, pixelHeight];
        this._layoutImage();
    }

    setGeometry(x, y, width, height) {
        this.set_position(x, y);
        this.set_size(width, height);
        this._layoutImage();
        this.queue_relayout();
    }

    setViewport(source) {
        this._source = source;
        this._layoutImage();
    }

    _layoutImage() {
        if (!this._pixels)
            return;
        const [pw, ph] = this._pixels;
        const [x, y, width, height] = this._source ?? [0, 0, pw, ph];
        this._image.set_position(-x * this.width / width, -y * this.height / height);
        this._image.set_size(pw * this.width / width, ph * this.height / height);
    }

    vfunc_pick(context) {
        if (!this.should_pick(context))
            return;
        for (const [x, y, width, height] of this.inputRects) {
            const x2 = Math.min(x + width, this.width);
            const y2 = Math.min(y + height, this.height);
            if (x2 > x && y2 > y)
                this.pick_box(context, new Clutter.ActorBox({x1: x, y1: y, x2, y2}));
        }
    }
});

export class PointerBridge {
    constructor(stream, cancel, failed) {
        this._stream = stream;
        this._cancel = cancel;
        this._failed = failed;
        this._writer = new InputWriter(stream, cancel, failed);
        this._commandBytes = new Uint8Array(40);
        this._commandBytes.set([76, 83, 73, 50]);
        this._commandView = new DataView(this._commandBytes.buffer);
        this._closed = false;
        this._buttons = new Set();
        this._grab = null;
        this._capture = null;
        this._hover = null;
        this._menuActors = [];
        this._menuTop = null;
        this._outsideButtons = new Set();
        this._cursorImages = new Map();
        this._cursorBytes = 0;
        this._cursorMode = 0;
        this._cursorId = 0;
        this._cursorActor = new Clutter.Actor({reactive: false});
        this._cursorActor.connect('destroy', () => {
            this._cursorActor = null;
        });
        Main.layoutManager.addTopChrome(this._cursorActor);
    }

    addActor(actor, id) {
        actor.surfaceId = id;

    }

    selectOutput(index) {
        this._command(8, null, 0, 0, 0, index);
    }

    paintDone(id, cookie, time) {
        this._command(Command.PAINT, {surfaceId: id, revision: 0}, time, 0, 0, cookie);
    }

    keyboardCommand(type, actor, time, detail = 0, value = 0, extra = 0) {
        this._command(type, actor, time, 0, 0, detail, value, extra);
    }

    touchCommand(type, actor, time, x, y, id, epoch) {
        this._command(type, actor, time, x, y, id, 0, epoch);
    }

    textCommand(actor, state, op, a, b, text = '') {
        if (this._closed) return;
        const string = op <= 2 ? new TextEncoder().encode(text + '\0') : new Uint8Array();
        if (string.length > 4001) return;
        const bytes = new Uint8Array(52 + string.length), view = new DataView(bytes.buffer);
        bytes.set([76, 83, 73, 50]);
        const words = [Command.TEXT, actor.surfaceId, actor.revision, state.serial, 0, 0,
            state.id, state.epoch, 12 + string.length, op, a, b];
        words.forEach((word, i) => view.setUint32(4 + i * 4, word, true)); bytes.set(string, 52);
        this._writer.send(Command.TEXT, bytes, actor.surfaceId, actor.revision);
    }

    popupGrab(top, actors) {
        this._menuTop = top;
        this._menuActors = actors;
        if (top)
            this._capturePointer();
        else
            this._dropCapture();
    }

    dismissPopup() {
        if (this._menuTop)
            this._command(Command.POPUP_DISMISS, this._menuTop, 0, 0, 0);
    }

    removeActor(actor, id) {
        if (actor?._pointerSignal) {actor.disconnect(actor._pointerSignal); actor._pointerSignal = 0;}
        this._menuActors = this._menuActors.filter(a => a !== actor);
        if (this._menuTop === actor) {
            this._menuTop = null;
            this._dropCapture();
        }
        if (this._grab === actor) {
            this._grab = null;
            this._buttons.clear();
            this._dropCapture();
        }
        if (this._hover === actor) {
            if (actor && !actor.bridgeDestroyed)
                actor.set_cursor_type(Clutter.CursorType.DEFAULT);
            this._hover = null;
            this._command(4, null, 0, 0, 0);
            this._cursorMode = 0;
            this._updateCursor();
        }
        const image = this._cursorImages.get(id);
        if (image) {
            this._cursorBytes -= image.bytes;
            this._cursorImages.delete(id);
        }
    }

    applyState(actor, payload) {
        if (payload.length < 16 || (payload.length - 16) % 16)
            throw new Error('invalid input region record');
        const v = new DataView(payload.buffer, payload.byteOffset, payload.byteLength);
        const count = v.getUint32(12, true);
        if (count > 2048 || payload.length !== 16 + count * 16 ||
            v.getUint32(4, true) > 1 || v.getUint32(8, true) > 1)
            throw new Error('invalid input region bounds');
        actor.revision = v.getUint32(0, true);
        const eligible = v.getUint32(4, true) === 1;
        const infinite = v.getUint32(8, true) === 1;
        const rects = [];
        for (let i = 0; i < count; i++) {
            const at = 16 + i * 16;
            const rect = [v.getInt32(at, true), v.getInt32(at + 4, true),
                v.getUint32(at + 8, true), v.getUint32(at + 12, true)];
            if (rect[0] < 0 || rect[1] < 0 || rect[0] + rect[2] > 4096 || rect[1] + rect[3] > 4096)
                throw new Error('invalid input rectangle');
            rects.push(rect);
        }
        actor.inputRects = eligible ? (infinite ? [[0, 0, actor.width, actor.height]] : rects) : [];
        const listening = eligible && (actor.inputRects.length || this._grab === actor);
        if (listening && !actor._pointerSignal)
            actor._pointerSignal = actor.connect('event', (_actor, event) => this._menuTop && !this._grab
                ? this._captureEvent(event) : this._event(actor, event));
        else if (!listening && actor._pointerSignal) {
            actor.disconnect(actor._pointerSignal); actor._pointerSignal = 0;
        }
        actor.reactive = actor.inputRects.length > 0;
        // Region edits alter picking even when neither pixels nor size change.
        actor.queue_relayout();
        if (!eligible)
            this.removeActor(actor, -1);
    }

    cursorImage(id, content, width, height, bytes) {
        this._cursorBytes -= this._cursorImages.get(id)?.bytes ?? 0;
        if (this._cursorBytes + bytes > 64 * 1024 * 1024)
            throw new Error('cursor image cache exceeded');
        if (content) {
            this._cursorImages.set(id, {content, width, height, bytes});
            this._cursorBytes += bytes;
        } else {
            this._cursorImages.delete(id);
        }
        this._updateCursor();
    }

    cursorControl(id, mode, x, y) {
        if (mode > 2)
            throw new Error('invalid cursor mode');
        this._cursorId = id;
        this._cursorMode = mode;
        this._hotspot = [x, y];
        this._updateCursor();
    }

    _updateCursor() {
        if (!this._cursorActor)
            return;
        if (this._hover?.bridgeDestroyed)
            this._hover = null;
        const custom = this._hover && this._cursorMode === 2
            ? this._cursorImages.get(this._cursorId) : null;
        this._hover?.set_cursor_type(this._cursorMode === 0
            ? Clutter.CursorType.DEFAULT : Clutter.CursorType.NONE);
        this._capture?.set_cursor_type(this._cursorMode === 0
            ? Clutter.CursorType.DEFAULT : Clutter.CursorType.NONE);
        if (custom) {
            const [x, y] = global.get_pointer();
            this._cursorActor.set_content(custom.content);
            this._cursorActor.set_size(custom.width, custom.height);
            this._cursorActor.set_position(x - this._hotspot[0], y - this._hotspot[1]);
            this._cursorActor.get_parent().set_child_above_sibling(this._cursorActor, null);
            this._cursorActor.show();
        } else {
            this._cursorActor.hide();
            this._cursorActor.set_content(null);
        }
    }

    _event(actor, event) {
        if (this._closed || actor.bridgeDestroyed)
            return Clutter.EVENT_PROPAGATE;
        const type = event.type();
        if (![Clutter.EventType.ENTER, Clutter.EventType.LEAVE, Clutter.EventType.MOTION,
            Clutter.EventType.BUTTON_PRESS, Clutter.EventType.BUTTON_RELEASE,
            Clutter.EventType.SCROLL].includes(type))
            return Clutter.EVENT_PROPAGATE;
        const receiver = this._grab ?? actor;
        const [stageX, stageY] = event.get_coords();
        const [ok, x, y] = receiver.transform_stage_point(stageX, stageY);
        if (!ok)
            return Clutter.EVENT_STOP;
        const time = event.get_time();
        if (type === Clutter.EventType.LEAVE) {
            if (!this._grab && this._hover === actor) {
                this._hover = null;
                actor.set_cursor_type(Clutter.CursorType.DEFAULT);
                this._command(4, null, time, 0, 0);
                this._updateCursor();
            }
            return Clutter.EVENT_PROPAGATE;
        }
        const changed = this._hover !== receiver;
        if (changed && this._hover && !this._hover.bridgeDestroyed)
            this._hover.set_cursor_type(Clutter.CursorType.DEFAULT);
        this._hover = receiver;
        if (type === Clutter.EventType.MOTION)
            this._command(1, receiver, time, x, y);
        else if (changed || type === Clutter.EventType.ENTER)
            this._command(4, receiver, time, x, y);
        if (type === Clutter.EventType.BUTTON_PRESS || type === Clutter.EventType.BUTTON_RELEASE) {
            const raw = event.get_event_code();
            const button = raw >= 0x110 && raw <= 0x11f ? raw :
                ({1: 0x110, 2: 0x112, 3: 0x111, 8: 0x113, 9: 0x114})[event.get_button()];
            if (!button)
                return Clutter.EVENT_STOP;
            const pressed = type === Clutter.EventType.BUTTON_PRESS;
            this._command(2, receiver, time, x, y, button, pressed ? 1 : 0);
            if (pressed) {
                this._grab = receiver;
                this._buttons.add(button);
                this._capturePointer();
            } else {
                this._buttons.delete(button);
                if (!this._buttons.size) {
                    this._grab = null;
                    this._dropCapture();
                }
            }
        } else if (type === Clutter.EventType.SCROLL) {
            let dx = 0, dy = 0;
            const direction = event.get_scroll_direction();
            if (direction === Clutter.ScrollDirection.SMOOTH) {
                [dx, dy] = event.get_scroll_delta();
            } else {
                dx = direction === Clutter.ScrollDirection.LEFT ? -1 : direction === Clutter.ScrollDirection.RIGHT ? 1 : 0;
                dy = direction === Clutter.ScrollDirection.UP ? -1 : direction === Clutter.ScrollDirection.DOWN ? 1 : 0;
            }
            const source = ({[Clutter.ScrollSource.WHEEL]: 0, [Clutter.ScrollSource.FINGER]: 1,
                [Clutter.ScrollSource.CONTINUOUS]: 2})[event.get_scroll_source()] ?? 2;
            // Clutter supplies a smooth/discrete pair for wheel ticks. Match
            // Mutter's v5 routing: wheel discrete, other sources smooth only.
            if ((source === 0) === (direction === Clutter.ScrollDirection.SMOOTH))
                return Clutter.EVENT_STOP;
            const finish = event.get_scroll_finish_flags();
            if (dy || (finish & Clutter.ScrollFinishFlags.VERTICAL))
                this._command(3, receiver, time, x, y, 0, Math.round(dy * 10 * 256), source | ((finish & 2) ? 256 : 0));
            if (dx || (finish & Clutter.ScrollFinishFlags.HORIZONTAL))
                this._command(3, receiver, time, x, y, 1, Math.round(dx * 10 * 256), source | ((finish & 1) ? 256 : 0));
        }
        this._updateCursor();
        return type === Clutter.EventType.ENTER ? Clutter.EVENT_PROPAGATE : Clutter.EVENT_STOP;
    }

    _capturePointer() {
        if (this._capture)
            return;
        // Clutter.Actor has no implicit raw-event grab. A temporary picking
        // actor captures pointer releases outside the button without taking a
        // stage/keyboard grab or synthesizing input into the native window.
        const [width, height] = global.stage.get_size();
        this._capture = new Clutter.Actor({reactive: true, width, height});
        this._capture.connect('destroy', capture => {
            if (this._capture === capture)
                this._capture = null;
        });
        this._capture.connect('event', (_capture, event) => this._captureEvent(event));
        Main.layoutManager.addTopChrome(this._capture);
    }

    _captureEvent(event) {
        if (this._closed)
            return Clutter.EVENT_PROPAGATE;
        const type = event.type();
        const crossing = type === Clutter.EventType.ENTER || type === Clutter.EventType.LEAVE;
        if (![Clutter.EventType.ENTER, Clutter.EventType.LEAVE, Clutter.EventType.MOTION,
            Clutter.EventType.BUTTON_PRESS, Clutter.EventType.BUTTON_RELEASE, Clutter.EventType.SCROLL].includes(type))
            return Clutter.EVENT_PROPAGATE;
        if (this._grab)
            return this._event(this._grab, event);
        const [sx, sy] = event.get_coords();
        const actor = [...this._menuActors].reverse().find(a => {
            if (a.bridgeDestroyed)
                return false;
            const [ok, x, y] = a.transform_stage_point(sx, sy);
            return ok && a.inputRects.some(([rx, ry, w, h]) => x >= rx && y >= ry &&
                x < Math.min(rx + w, a.width) && y < Math.min(ry + h, a.height));
        });
        if (actor && type === Clutter.EventType.LEAVE)
            return Clutter.EVENT_PROPAGATE;
        if (actor && !this._outsideButtons.size)
            return this._event(actor, event);
        if (this._hover) {
            if (!this._hover.bridgeDestroyed)
                this._hover.set_cursor_type(Clutter.CursorType.DEFAULT);
            this._hover = null;
            this._command(Command.FOCUS, null, event.get_time(), 0, 0);
            this._updateCursor();
        }
        if (type === Clutter.EventType.BUTTON_PRESS) {
            this._outsideButtons.add(event.get_button());
            this.dismissPopup();
        } else if (type === Clutter.EventType.BUTTON_RELEASE) {
            this._outsideButtons.delete(event.get_button());
            this._dropCapture();
        }
        return crossing ? Clutter.EVENT_PROPAGATE : Clutter.EVENT_STOP;
    }

    _dropCapture(force = false) {
        if (!force && (this._menuTop || this._outsideButtons.size || this._buttons.size))
            return;
        if (!this._capture)
            return;
        const actor = this._capture;
        this._capture = null;
        Main.layoutManager.removeChrome(actor);
        actor.destroy();
    }

    _command(type, actor, time, x, y, detail = 0, value = 0, extra = 0) {
        if (this._closed)
            return;
        const v = this._commandView, id = actor?.surfaceId ?? 0, revision = actor?.revision ?? 0;
        v.setUint32(4, type, true); v.setUint32(8, id, true); v.setUint32(12, revision, true);
        v.setUint32(16, time, true); v.setInt32(20, Math.round(x * 256), true); v.setInt32(24, Math.round(y * 256), true);
        v.setUint32(28, detail, true); v.setUint32(32, value, true); v.setUint32(36, extra, true);
        this._writer.send(type, this._commandBytes, id, revision, true);
    }

    destroy() {
        this._closed = true;
        this._writer.destroy();
        if (this._hover && !this._hover.bridgeDestroyed)
            this._hover.set_cursor_type(Clutter.CursorType.DEFAULT);
        this._hover = null;
        this._grab = null;
        this._buttons.clear();
        this._menuTop = null;
        this._menuActors = [];
        this._outsideButtons.clear();
        this._dropCapture(true);
        this._updateCursor();
        this._cursorImages.clear();
        if (this._cursorActor) {
            Main.layoutManager.removeChrome(this._cursorActor);
            this._cursorActor.destroy();
        }
    }
}
