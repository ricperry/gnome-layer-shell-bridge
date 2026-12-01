import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import Graphene from 'gi://Graphene';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';

const utf8 = new TextEncoder();
import {chars, bytes} from './utf8.js';

const Focus = GObject.registerClass(class BridgeTextFocus extends Clutter.InputFocus {
    vfunc_request_surrounding() { this.owner?.surrounding(); }
    vfunc_commit_text(text) { this.owner?.result(2, 0, 0, text); }
    vfunc_set_preedit_text(text, cursor, anchor) {
        text ??= '';
        const n = Array.from(text).length;
        this.owner?.result(1, cursor > n ? -1 : bytes(text, cursor), anchor > n ? -1 : bytes(text, anchor), text);
    }
    vfunc_delete_surrounding(offset, length) { this.owner?.delete(offset, length); }
});

// One adapter per active text session; callbacks carry its resource/epoch token.
export class TextBridge {
    constructor(pointer) { this.pointer = pointer; }

    state(actor, state) {
        actor.textState = state;
        if (this.actor === actor) {
            if (!state.enabled || state.epoch !== this.stateValue?.epoch)
                this.stop();
            if (state.enabled)
                this.start(actor);
        }
    }

    start(actor) {
        const state = actor.textState;
        if (!state?.enabled)
            return;
        if (this.actor !== actor || this.stateValue?.epoch !== state.epoch) {
            this.stop();
            this.actor = actor;
            this.stateValue = state;
            this.focus = new Focus(); this.focus.owner = this;
            Main.inputMethod.focus_in(this.focus);
            this.focus.set_can_show_preedit(true);
            this.geometrySignal = actor.connect('notify::allocation', () => this.cursor());
        }
        this.stateValue = state;
        this.focus.set_content_hints(state.hints & 1023);
        const purposes = [Clutter.InputContentPurpose.NORMAL, Clutter.InputContentPurpose.ALPHA,
            Clutter.InputContentPurpose.DIGITS, Clutter.InputContentPurpose.NUMBER,
            Clutter.InputContentPurpose.PHONE, Clutter.InputContentPurpose.URL,
            Clutter.InputContentPurpose.EMAIL, Clutter.InputContentPurpose.NAME,
            Clutter.InputContentPurpose.PASSWORD, Clutter.InputContentPurpose.PIN,
            Clutter.InputContentPurpose.DATE, Clutter.InputContentPurpose.TIME,
            Clutter.InputContentPurpose.DATETIME, Clutter.InputContentPurpose.TERMINAL];
        this.focus.set_content_purpose(purposes[state.purpose] ?? Clutter.InputContentPurpose.NORMAL);
        this.surrounding(); this.cursor();
    }

    surrounding() {
        const s = this.stateValue;
        if (this.focus?.is_focused() && s?.surrounding)
            this.focus.set_surrounding(s.text, chars(s.text, s.cursor), chars(s.text, s.anchor));
    }

    cursor() {
        const s = this.stateValue;
        if (!this.focus?.is_focused() || !s?.hasRect || !this.actor)
            return;
        const [x, y] = this.actor.get_transformed_position();
        this.focus.set_cursor_location(new Graphene.Rect().init(x + s.rect[0], y + s.rect[1], s.rect[2], s.rect[3]));
    }

    delete(offset, length) {
        const s = this.stateValue;
        if (!s?.surrounding) return;
        const cursor = chars(s.text, s.cursor), start = cursor + offset, end = start + length;
        if (start < 0 || start > cursor || end < cursor || end > Array.from(s.text).length) return;
        this.result(3, s.cursor - bytes(s.text, start), bytes(s.text, end) - s.cursor);
    }

    result(op, a, b, text = '') {
        if (!this.actor || !this.stateValue?.enabled) return;
        if (op === 2) this.result(1, 0, 0, '');
        if (utf8.encode(text).length > 4000) return;
        this.pointer.textCommand(this.actor, this.stateValue, op, a, b, text);
        if (!this.idle) this.idle = GLib.idle_add(GLib.PRIORITY_DEFAULT, () => {
            this.idle = 0;
            if (this.actor) this.pointer.textCommand(this.actor, this.stateValue, 4, 0, 0);
            return GLib.SOURCE_REMOVE;
        });
    }

    event(event) {
        if (!this.focus?.is_focused()) return false;
        if (this.focus.process_event(event)) return true;
        return [Clutter.EventType.KEY_PRESS, Clutter.EventType.KEY_RELEASE].includes(event.type()) && this.focus.filter_event(event);
    }

    stop() {
        if (!this.actor) return;
        if (this.idle) {GLib.Source.remove(this.idle); this.idle = 0;}
        this.pointer.textCommand(this.actor, this.stateValue, 1, 0, 0, '');
        this.pointer.textCommand(this.actor, this.stateValue, 4, 0, 0);
        this.actor.disconnect(this.geometrySignal);
        this.actor = null;
        const focus = this.focus; this.focus = null; focus.owner = null;
        if (focus.is_focused()) {
            // InputFocus.reset() may COMMIT cached preedit. Shell's focus_out
            // resets the IBus context; destroying this adapter discards its cache.
            if (Main.inputMethod.currentFocus === focus) Main.inputMethod.focus_out();
        }
        this.stateValue = null;
    }
}
