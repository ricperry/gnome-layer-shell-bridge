import Clutter from 'gi://Clutter';
import Meta from 'gi://Meta';
import Shell from 'gi://Shell';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as KeyboardManager from 'resource:///org/gnome/shell/misc/keyboardManager.js';
import {TextBridge} from './text.js';

// No polling and no key listener on the stage while chat is inactive.
export class KeyboardBridge {
    constructor(pointer, actors, settings, outputChanged) {
        this._pointer = pointer;
        this._actors = actors;
        this._outputChanged = outputChanged;
        this._settings = settings;
        this._group = null;
        this._keys = new Set();
        this._text = new TextBridge(pointer);
        this._focusSignal = global.display.connect('notify::focus-window', () => {
            const window = global.display.focus_window;
            // Shell keyboard focus may temporarily clear Meta's native focus.
            if (this._actor && !this._opening && window && window !== this._window)
                this.close();
        });
        this._stageSignal = global.stage.connect('notify::key-focus', () => {
            if (this._actor && !this._opening && global.stage.get_key_focus() !== this._actor)
                this.close();
        });
        this._mapSignal = global.backend.connect('keymap-changed', () => { this._group = null; this.close(); });
        this._groupSignal = global.backend.connect('keymap-layout-group-changed', (_backend, group) => {
            this._group = group;
            this.close();
        });
    }

    _shortcut() {
        const needed = [...this._actors.values()].some(a => a.keyboardReady && !a.bridgeDestroyed);
        if (needed && !this._registered) {
            Main.wm.addKeybinding('toggle-chat', this._settings, Meta.KeyBindingFlags.IGNORE_AUTOREPEAT,
                Shell.ActionMode.NORMAL, () => this.toggle());
            this._registered = true;
        } else if (!needed && this._registered) {
            Main.wm.removeKeybinding('toggle-chat');
            this._registered = false;
        }
    }

    get focusWindow() {
        return this._actor ? this._window : null;
    }

    state(actor, generation, layouts, mode, ready, names) {
        const changed = actor.keyboardGeneration !== generation;
        actor.keyboardGeneration = generation;
        actor.keyboardLayouts = layouts;
        actor.keyboardLayoutNames = names;
        actor.keyboardReady = ready && mode === 2;
        if (this._actor === actor && (!actor.keyboardReady || changed))
            this.close();
        this._shortcut();
        if (actor === this._popupActor && actor.keyboardReady && this._actor !== actor)
            this.open(actor);
    }

    remove(actor) {
        if (actor)
            actor.keyboardReady = false;
        if (actor && this._actor === actor)
            this.close();
        this._shortcut();
    }

    toggle() {
        if (this._actor) {
            this.close();
            return;
        }
        const window = global.display.focus_window;
        const index = window?.get_monitor() ?? Main.layoutManager.primaryIndex;
        const monitor = Main.layoutManager.monitors[index];
        if (!monitor || Main.overview.visible || Main.modalCount)
            return;
        const actor = [...this._actors.values()].reverse().find(a => a.keyboardReady &&
            !a.bridgeDestroyed && a.x >= monitor.x && a.x < monitor.x + monitor.width &&
            a.y >= monitor.y && a.y < monitor.y + monitor.height);
        if (!actor)
            return;
        this.open(actor);
    }

    popup(actor) {
        const owned = this._popupActor;
        this._popupActor = actor;
        if (actor?.keyboardReady)
            this.open(actor);
        else if (owned && this._actor === owned)
            this.close();
    }

    open(actor) {
        if (this._actor === actor)
            return;
        const window = this._window ?? global.display.focus_window;
        if (this._actor)
            this.close();
        if (Main.overview.visible || Main.modalCount)
            return;
        const manager = KeyboardManager.getKeyboardManager();
        const name = global.stage.context.get_backend().get_default_seat().get_keymap().get_current_display_name();
        const matches = actor.keyboardLayoutNames.map((n, i) => n && n === name ? i : -1).filter(i => i >= 0);
        const group = this._group ?? (!manager.isExternal() ? manager._current?.groupIndex : null) ??
            (matches.length === 1 ? matches[0] : null) ??
            (actor.keyboardLayouts === 1 ? 0 : null);
        if (group === null || group >= actor.keyboardLayouts) {
            console.error('Layer shell bridge: active external keyboard layout is unknown');
            return;
        }
        this._activeGroup = group;
        this._lastModifiers = null;
        this._actor = actor;
        this._window = window;
        this._opening = true;
        this._eventSignal = actor.connect('key-press-event', (_actor, event) => this._key(event, true));
        this._releaseSignal = actor.connect('key-release-event', (_actor, event) => this._key(event, false));
        this._stateSignal = actor.connect('event', (_actor, event) => {
            if (this._text.event(event))
                return Clutter.EVENT_STOP;
            if (event.type() !== Clutter.EventType.KEY_STATE)
                return Clutter.EVENT_PROPAGATE;
            this._modifiers(event);
            return Clutter.EVENT_STOP;
        });
        this._wasReactive = actor.reactive;
        actor.reactive = true;
        this._modal = Main.pushModal(actor, {actionMode: Shell.ActionMode.NORMAL});
        this._opening = false;
        if (!this._modal || this._modal.is_revoked() || global.stage.get_grab_actor() !== actor ||
            global.stage.get_key_focus() !== actor) {
            this.close();
            return;
        }
        this._revokedSignal = this._modal.connect('notify::revoked', () => {
            if (this._modal?.is_revoked())
                this.close();
        });
        this._pointer.keyboardCommand(9, actor, 0, actor.keyboardGeneration);
        const event = Clutter.get_current_event();
        if (event && [Clutter.EventType.KEY_PRESS, Clutter.EventType.KEY_RELEASE,
            Clutter.EventType.KEY_STATE].includes(event.type()))
            this._modifiers(event);
        else {
            const map = global.stage.context.get_backend().get_default_seat().get_keymap();
            const locks = (map.get_caps_lock_state() ? Clutter.ModifierType.LOCK_MASK : 0) |
                (map.get_num_lock_state() ? Clutter.ModifierType.MOD2_MASK : 0);
            this._sendModifiers(global.get_pointer()[2] & 255 & ~locks, 0, locks);
            this._needsExactModifiers = true;
        }
        this._outputChanged();
        this._text.start(actor);
    }

    textState(actor, state) {
        this._text.state(actor, state);
        if (this._actor === actor && state.enabled)
            this._text.start(actor);
    }

    _modifiers(event) {
        const [pressed, latched, locked] = event.get_key_state();
        this._sendModifiers(pressed, latched, locked);
        this._needsExactModifiers = false;
    }

    _sendModifiers(pressed, latched, locked) {
        const value = [pressed, latched, locked, this._activeGroup];
        if (this._lastModifiers?.every((n, i) => n === value[i]))
            return;
        this._lastModifiers = value;
        this._pointer.keyboardCommand(11, this._actor, this._activeGroup, pressed, latched, locked);
    }

    _key(event, pressed) {
        if (!this._actor)
            return Clutter.EVENT_PROPAGATE;
        if (this._needsExactModifiers)
            this._modifiers(event);
        if (pressed && event.get_key_symbol() === Clutter.KEY_Escape) {
            if (this._popupActor === this._actor)
                this._pointer.dismissPopup();
            this.close();
            return Clutter.EVENT_STOP;
        }
        if (event.get_flags() & Clutter.EventFlags.FLAG_REPEATED)
            return Clutter.EVENT_STOP;
        const code = event.get_key_code() - 8;
        if (code < 0 || code > 767 || (pressed && this._keys.has(code)) || (!pressed && !this._keys.has(code)))
            return Clutter.EVENT_STOP;
        if (pressed)
            this._keys.add(code);
        else
            this._keys.delete(code);
        this._pointer.keyboardCommand(10, this._actor, event.get_time(), code, pressed ? 1 : 0);
        return Clutter.EVENT_STOP;
    }

    close() {
        const actor = this._actor;
        if (!actor)
            return;
        if (this._popupActor === actor)
            this._pointer.dismissPopup();
        this._text.stop();
        this._actor = null;
        this._pointer.keyboardCommand(9, null, 0);
        this._keys.clear();
        actor.disconnect(this._eventSignal);
        actor.disconnect(this._releaseSignal);
        actor.disconnect(this._stateSignal);
        actor.reactive = actor.inputRects.length > 0;
        const modal = this._modal;
        this._modal = null;
        if (modal) {
            if (this._revokedSignal)
                modal.disconnect(this._revokedSignal);
            this._revokedSignal = 0;
            Main.popModal(modal);
        }
        this._window = null;
        this._outputChanged();
    }

    destroy() {
        this.close();
        if (this._registered)
            Main.wm.removeKeybinding('toggle-chat');
        global.display.disconnect(this._focusSignal);
        global.stage.disconnect(this._stageSignal);
        global.backend.disconnect(this._mapSignal);
        global.backend.disconnect(this._groupSignal);
    }
}
