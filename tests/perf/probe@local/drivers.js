import Clutter from 'gi://Clutter';
import GLib from 'gi://GLib';

// Cadences and event sequences match the frozen native baseline fixtures.
export class Driver {
    constructor(scenario) {
        this.scenario = scenario;
        const seat = global.stage.context.get_backend().get_default_seat();
        if (['pointer', 'popup'].includes(scenario))
            this.pointer = seat.create_virtual_device(Clutter.InputDeviceType.POINTER_DEVICE);
        if (['keyboard', 'ime'].includes(scenario))
            this.keyboard = seat.create_virtual_device(Clutter.InputDeviceType.KEYBOARD_DEVICE);
        if (scenario === 'touch')
            this.touch = seat.create_virtual_device(Clutter.InputDeviceType.TOUCHSCREEN_DEVICE);
    }

    async aim() {
        for (let i = 0; i < 8; i++) {
            const [x, y] = global.get_pointer();
            if (x === 512 && y === 384)
                break;
            this.pointer.notify_relative_motion(GLib.get_monotonic_time(), 512 - x, 384 - y);
            await new Promise(resolve => GLib.timeout_add_once(GLib.PRIORITY_DEFAULT, 50, resolve));
        }
    }

    key(key) {
        const now = GLib.get_monotonic_time();
        this.keyboard.notify_keyval(now, key, Clutter.KeyState.PRESSED);
        this.keyboard.notify_keyval(now, key, Clutter.KeyState.RELEASED);
    }

    openChat() {
        this.keyboard.notify_keyval(GLib.get_monotonic_time(), Clutter.KEY_Super_L, Clutter.KeyState.PRESSED);
        this.key(Clutter.KEY_F10);
        this.keyboard.notify_keyval(GLib.get_monotonic_time(), Clutter.KEY_Super_L, Clutter.KeyState.RELEASED);
    }

    move(x, y) {
        const [oldX, oldY] = global.get_pointer();
        this.pointer.notify_relative_motion(GLib.get_monotonic_time(), x - oldX, y - oldY);
    }

    click(button) {
        const now = GLib.get_monotonic_time();
        this.pointer.notify_button(now, button, Clutter.ButtonState.PRESSED);
        this.pointer.notify_button(now, button, Clutter.ButtonState.RELEASED);
    }

    start() {
        if (this.source)
            throw new Error('Driver already active');
        this.counts = {};
        if (['passive', 'waits'].includes(this.scenario))
            return;
        this.counts = this.scenario === 'pointer' ? {ticks: 0, clicks: 0}
            : this.scenario === 'popup' ? {ticks: 0, opens: 0, dismissals: 0}
            : this.scenario === 'touch' ? {ticks: 0, taps: 0} : {keys: 0};
        const delay = this.scenario === 'pointer' ? 16 : this.scenario === 'touch' ? 25 : 125;
        this.source = GLib.timeout_add(GLib.PRIORITY_DEFAULT, delay, () => {
            const c = this.counts;
            const now = GLib.get_monotonic_time();
            if (this.scenario === 'pointer') {
                this.move(512 + (c.ticks % 2 ? 3 : -3), 384);
                if (++c.ticks % 30 === 0) {
                    this.click(1);
                    c.clicks++;
                }
            } else if (this.scenario === 'popup') {
                const phase = c.ticks++ % 8;
                if (phase === 0)
                    this.move(512, 384);
                else if (phase === 1) {
                    this.click(3);
                    c.opens++;
                } else if (phase === 3)
                    this.move(100, 150);
                else if (phase === 4) {
                    this.click(1);
                    c.dismissals++;
                }
            } else if (this.scenario === 'touch') {
                const phase = c.ticks++ % 16;
                if (phase === 0) {
                    this.touch.notify_touch_down(now, 0, 512, 384);
                    this.down = true;
                } else if (phase <= 4)
                    this.touch.notify_touch_motion(now, 0, 512 + phase % 2, 384);
                else if (phase === 5) {
                    this.touch.notify_touch_up(now, 0);
                    this.down = false;
                    c.taps++;
                }
            } else {
                const phrase = this.scenario === 'ime'
                    ? [Clutter.KEY_k, Clutter.KEY_a, Clutter.KEY_n, Clutter.KEY_j,
                        Clutter.KEY_i, Clutter.KEY_space, Clutter.KEY_space, Clutter.KEY_Return]
                    : [Clutter.KEY_a, Clutter.KEY_a, Clutter.KEY_a, Clutter.KEY_a,
                        Clutter.KEY_BackSpace, Clutter.KEY_BackSpace, Clutter.KEY_BackSpace, Clutter.KEY_BackSpace];
                this.key(phrase[c.keys++ % 8]);
            }
            return GLib.SOURCE_CONTINUE;
        });
    }

    stop() {
        if (this.source)
            GLib.Source.remove(this.source);
        this.source = 0;
        if (this.down) {
            this.touch.notify_touch_up(GLib.get_monotonic_time(), 0);
            this.down = false;
            this.counts.taps++;
        }
        return this.counts ?? {};
    }

    destroy() {
        this.stop();
        this.pointer = this.keyboard = this.touch = null;
    }
}
