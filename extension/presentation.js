// Shell chrome alone does not inhibit Mutter 51's native onscreen optimization.
// Own one compositor reference while any committed bridge image is onscreen.
export class OverlayPresentation {
    constructor(compositor, stage, outputs) {
        this._compositor = compositor;
        this._stage = stage;
        this._outputs = outputs;
        this._actors = new Map();
        this._held = false;
        this._destroyed = false;
    }

    add(actor) {
        if (this._destroyed || this._actors.has(actor))
            return;
        const signals = [];
        this._actors.set(actor, signals);
        for (const signal of ['notify::mapped', 'notify::visible', 'notify::opacity',
            'notify::x', 'notify::y', 'notify::width', 'notify::height'])
            signals.push(actor.connect(signal, () => this.update()));
        signals.push(actor.connect('destroy', () => this.remove(actor)));
        this.update();
    }

    _visible(actor) {
        // Use output geometry, not stage views: the first image must inhibit
        // scanout even before Clutter has painted/assigned the actor to a view.
        return actor._pixels && !actor.bridgeDestroyed && actor.is_mapped() &&
            actor.opacity > 0 && actor.width > 0 && actor.height > 0 &&
            this._outputs.some(rect => actor.x < rect.x + rect.width &&
                actor.x + actor.width > rect.x && actor.y < rect.y + rect.height &&
                actor.y + actor.height > rect.y);
    }

    _setHeld(held) {
        if (held === this._held)
            return;
        if (held)
            this._compositor.disable_unredirect();
        else
            this._compositor.enable_unredirect();
        this._held = held;
        // The inhibitor changes a counter, not damage. Wake a stationary game
        // once on both transitions, including removal of the final overlay.
        this._stage.queue_redraw();
    }

    update() {
        if (!this._destroyed)
            this._setHeld([...this._actors.keys()].some(actor => this._visible(actor)));
    }

    remove(actor) {
        const signals = this._actors.get(actor);
        if (!signals)
            return;
        this._actors.delete(actor);
        // Release before other actor teardown callbacks can fail.
        this.update();
        for (const signal of signals)
            actor.disconnect(signal);
    }

    destroy() {
        if (this._destroyed)
            return;
        this._destroyed = true;
        this._setHeld(false);
        for (const [actor, signals] of this._actors) {
            for (const signal of signals)
                actor.disconnect(signal);
        }
        this._actors.clear();
    }
}
