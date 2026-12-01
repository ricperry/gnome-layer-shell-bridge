import Gio from 'gi://Gio';
import GLib from 'gi://GLib';

// One ordered stream. Only an idle, complete fixed command may use nonblocking
// I/O; variable text and partial tails always retain the asynchronous ordering.
export class InputWriter {
    constructor(stream, cancel, failed) {
        this.stream = stream; this.cancel = cancel; this.failed = failed;
        this.queue = []; this.writing = false; this.closed = false;
        this.canPoll = typeof stream.write_nonblocking === 'function' && stream.can_poll();
    }
    send(type, bytes, target = 0, revision = 0, borrowed = false) {
        if (this.closed) return;
        let replaceable = bytes.length === 40;
        if (replaceable && this.canPoll && !this.writing && !this.queue.length) {
            try {
                const n = this.stream.write_nonblocking(bytes, this.cancel);
                if (n === bytes.length) return;
                if (n > 0) {bytes = bytes.subarray(n); replaceable = false;}
            } catch (error) {
                if (!error.matches?.(Gio.io_error_quark(), Gio.IOErrorEnum.WOULD_BLOCK)) {this.fail(error); return;}
            }
        }
        if (borrowed) bytes = bytes.slice();
        const previous = this.queue.at(-1);
        const item = {type, bytes, target, revision, replaceable};
        if (type === 1 && replaceable && previous?.type === 1 && previous.replaceable && previous.target === target && previous.revision === revision)
            this.queue[this.queue.length - 1] = item;
        else this.queue.push(item);
        if (this.queue.length > 256) {this.fail(new Error('input backlog exceeded')); return;}
        this.write();
    }
    write() {
        if (this.closed || this.writing || !this.queue.length) return;
        this.writing = true; this.activeBytes = this.queue.shift().bytes;
        this.stream.write_all_async(this.activeBytes, GLib.PRIORITY_DEFAULT, this.cancel, (stream, result) => {
            try {stream.write_all_finish(result);} catch (error) {if (!this.closed) this.fail(error);}
            this.activeBytes = null; this.writing = false; this.write();
        });
    }
    fail(error) {if (this.closed) return; this.closed = true; this.queue = []; this.failed(error);}
    destroy() {this.closed = true; this.queue = [];}
}
