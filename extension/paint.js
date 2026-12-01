import GLib from 'gi://GLib';

// Subscribe only while a client has requested a paint scheduling callback.
// An after-paint acknowledgement deliberately makes no scanout claim.
export class PaintPacer {
    constructor(pointer) {
        this._pointer = pointer;
        this._pending = new Map();
        this._signal = 0;
    }

    request(actor, cookie) {
        this.remove(actor.surfaceId);
        const entry = {actor, cookie, signals: []};
        this._pending.set(actor.surfaceId, entry);
        for (const signal of ['stage-views-changed', 'notify::mapped', 'notify::x',
            'notify::y', 'notify::width', 'notify::height'])
            entry.signals.push(actor.connect(signal, () => this._reconcile()));
        entry.signals.push(actor.connect('destroy', () => this.remove(actor.surfaceId)));
        this._reconcile();
        if (this._visible(actor))
            actor.queue_redraw();
    }

    _visible(actor) {
        return !actor.bridgeDestroyed && actor.is_mapped() && actor.peek_stage_views().some(view => {
            const rect = view.layout;
            return actor.x < rect.x + rect.width && actor.x + actor.width > rect.x &&
                actor.y < rect.y + rect.height && actor.y + actor.height > rect.y;
        });
    }

    _reconcile() {
        const visible = [...this._pending.values()].filter(({actor}) => this._visible(actor));
        if (visible.length && !this._signal) {
            this._signal = global.stage.connect('after-paint', (_stage, view) => {
                const rect = view.layout;
                const time = Math.floor(GLib.get_monotonic_time() / 1000) >>> 0;
                for (const [id, {actor: target, cookie: token}] of this._pending) {
                    if (target.bridgeDestroyed) {
                        this._removeEntry(id);
                    } else if (target.is_mapped() && target.x < rect.x + rect.width &&
                        target.x + target.width > rect.x && target.y < rect.y + rect.height &&
                        target.y + target.height > rect.y) {
                        this._removeEntry(id);
                        this._pointer.paintDone(id, token, time);
                    }
                }
                this._reconcile();
            });
            for (const {actor} of visible)
                actor.queue_redraw();
        } else if (!visible.length && this._signal) {
            global.stage.disconnect(this._signal);
            this._signal = 0;
        }
    }

    _removeEntry(id) {
        const entry = this._pending.get(id);
        if (!entry)
            return;
        this._pending.delete(id);
        for (const signal of entry.signals)
            entry.actor.disconnect(signal);
    }

    remove(id) {
        this._removeEntry(id);
        this._reconcile();
    }

    destroy() {
        for (const id of [...this._pending.keys()])
            this._removeEntry(id);
        this._reconcile();
        this._pointer = null;
    }
}
