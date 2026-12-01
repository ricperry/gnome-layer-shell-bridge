import Clutter from 'gi://Clutter';
import {Command} from './protocol.js';

// Touch-only regions never become mouse-reactive. This capture exists only
// while a subscribed mapped surface can own contacts.
export class TouchBridge {
    constructor(pointer, actors) {
        this.pointer = pointer; this.actors = actors;
        this.contacts = new Map(); this.passthrough = new Set(); this.devices = new Map(); this.recent = new Map();
    }
    state(actor, revision, eligible, data) {
        if (data.length < 12 || (data.length - 12) % 16) throw Error('invalid touch region');
        const v = new DataView(data.buffer, data.byteOffset, data.byteLength);
        const infinite = v.getUint32(0, true), count = v.getUint32(4, true), client = v.getUint32(8, true);
        if (infinite > 1 || count > 2048 || data.length !== 12 + count * 16) throw Error('invalid touch region count');
        if (!eligible || actor.touchClient !== client) this.cancel(actor);
        actor.touchClient = client; actor.touchReady = eligible; actor.touchRevision = revision;
        actor.touchRects = infinite ? [[0, 0, actor.width, actor.height]] : Array.from({length: count}, (_, i) => {
            const at = 12 + i * 16;
            const rect = [v.getInt32(at, true), v.getInt32(at + 4, true), v.getUint32(at + 8, true), v.getUint32(at + 12, true)];
            if (rect.some(n => n < 0) || rect[0] + rect[2] > 4096 || rect[1] + rect[3] > 4096) throw Error('invalid touch bounds');
            return rect;
        });
        this.refresh();
    }
    popup(top, actors) {this.menu = top ? actors : null;}
    refresh() {
        const needed = [...this.actors.values()].some(a => a.touchReady && !a.bridgeDestroyed) || this.contacts.size;
        if (needed && !this.signal) {
            // Mutter handles wl_touch before stage capture. A touch sprite's
            // synchronous ENTER runs before its first DOWN: retarget that one
            // sprite here, before native delivery, without changing mouse picks.
            // A null stage also permits device notifications with no event actor.
            this.filter = Clutter.Event.add_filter(null, (event, actor) => this.crossing(event, actor));
            this.signal = global.stage.connect('captured-event', (_s, event) => this.event(event));
        }
        if (!needed && this.signal) {
            global.stage.disconnect(this.signal); this.signal = 0;
            Clutter.Event.remove_filter(this.filter); this.filter = 0;
            this.passthrough.clear(); this.devices.clear(); this.recent.clear();
        }
    }
    target(sx, sy) {
        return [...(this.menu ?? this.actors.values())].reverse().find(a => a.touchReady && !a.bridgeDestroyed &&
            a.touchRects.some(([x, y, w, h]) => sx >= a.x + x && sy >= a.y + y && sx < a.x + Math.min(x + w, a.width) && sy < a.y + Math.min(y + h, a.height)));
    }
    key(event) {
        const device = event.get_source_device();
        if (!this.devices.has(device)) {
            if (this.devices.size >= 32) return null;
            this.devices.set(device, this.devices.size);
        }
        return `${this.devices.get(device)}:${event.get_event_sequence().get_slot()}`;
    }
    crossing(event, picked) {
        if (event.type() !== Clutter.EventType.ENTER || !event.get_event_sequence() ||
            event.get_source_device()?.get_device_type() !== Clutter.InputDeviceType.TOUCHSCREEN_DEVICE)
            return Clutter.EVENT_PROPAGATE;
        const key = this.key(event);
        if (key === null || this.passthrough.has(key)) return Clutter.EVENT_PROPAGATE;
        const entry = this.contacts.get(key);
        const [x, y] = event.get_coords();
        const target = entry ? (entry.dead ? global.stage : entry.actor) : this.target(x, y);
        if (!target || target === picked || (!entry && this.contacts.size + this.passthrough.size >= 64))
            return Clutter.EVENT_PROPAGATE;
        const sprite = global.stage.context.get_backend().get_sprite(global.stage, event);
        // This GI virtual is the installed Sprite implementation. Calling it
        // outside an emission chain emits balanced leave/enter notifications.
        sprite.vfunc_set_current_actor(target, event.get_source_device(), event.get_time());
        return Clutter.EVENT_STOP;
    }
    cancel(actor) {
        if (!actor) return;
        let sent = false;
        for (const entry of this.contacts.values()) if (!entry.dead && entry.actor.touchClient === actor.touchClient) {
            if (!sent) this.pointer.touchCommand(Command.TOUCH_CANCEL, entry.actor, 0, 0, 0, 0, entry.actor.touchClient);
            sent = true; entry.dead = true;
        }
    }
    remove(actor) {if (actor) {this.cancel(actor); actor.touchReady = false;} this.refresh();}
    event(event) {
        const type = event.type(), device = event.get_source_device();
        if ([Clutter.EventType.BUTTON_PRESS, Clutter.EventType.BUTTON_RELEASE, Clutter.EventType.MOTION].includes(type)) {
            const previous = this.recent.get(device);
            return event.is_pointer_emulated() && previous !== undefined && event.get_time() - previous < 250
                ? Clutter.EVENT_STOP : Clutter.EVENT_PROPAGATE;
        }
        if (![Clutter.EventType.TOUCH_BEGIN, Clutter.EventType.TOUCH_UPDATE, Clutter.EventType.TOUCH_END, Clutter.EventType.TOUCH_CANCEL].includes(type))
            return Clutter.EVENT_PROPAGATE;
        const key = this.key(event);
        if (key === null) return Clutter.EVENT_PROPAGATE;
        let entry = this.contacts.get(key);
        const [sx, sy] = event.get_coords();
        if (type === Clutter.EventType.TOUCH_BEGIN && !entry) {
            const actor = this.target(sx, sy);
            if (!actor) {
                if (this.contacts.size + this.passthrough.size < 64) this.passthrough.add(key);
                return Clutter.EVENT_PROPAGATE;
            }
            const used = new Set([...this.contacts.values()].map(e => e.id));
            let id = 0; while (used.has(id)) id++;
            if (id >= 32) return Clutter.EVENT_PROPAGATE;
            entry = {actor, id, dead: false}; this.contacts.set(key, entry);
        }
        if (!entry) {
            if (type === Clutter.EventType.TOUCH_END || type === Clutter.EventType.TOUCH_CANCEL) this.passthrough.delete(key);
            return Clutter.EVENT_PROPAGATE;
        }
        this.recent.set(device, event.get_time());
        if (!entry.dead) {
            const op = type === Clutter.EventType.TOUCH_BEGIN ? Command.TOUCH_DOWN : type === Clutter.EventType.TOUCH_UPDATE ? Command.TOUCH_MOTION :
                type === Clutter.EventType.TOUCH_END ? Command.TOUCH_UP : Command.TOUCH_CANCEL;
            const target = {surfaceId: entry.actor.surfaceId, revision: entry.actor.touchRevision};
            if (op === Command.TOUCH_CANCEL) this.cancel(entry.actor);
            else this.pointer.touchCommand(op, target, event.get_time(), sx - entry.actor.x, sy - entry.actor.y, entry.id, entry.actor.touchClient);
        }
        if (type === Clutter.EventType.TOUCH_END || type === Clutter.EventType.TOUCH_CANCEL) this.contacts.delete(key);
        this.refresh();
        return Clutter.EVENT_STOP;
    }
    destroy() {
        for (const a of this.actors.values()) this.cancel(a);
        if (this.signal) global.stage.disconnect(this.signal);
        if (this.filter) Clutter.Event.remove_filter(this.filter);
        this.filter = 0;
        this.signal = 0; this.contacts.clear(); this.passthrough.clear(); this.devices.clear(); this.recent.clear();
    }
}
