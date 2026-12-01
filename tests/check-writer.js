import {InputWriter} from '../extension/writer.js';
const assert = (ok, message) => {if (!ok) throw Error(message);};
const bytes = (n, v) => new Uint8Array(n).fill(v);
const output = [], pending = []; let mode = 'full', fast = 0;
const stream = {
    can_poll: () => true,
    write_nonblocking(data) {
        fast++;
        if (mode === 'blocked') throw {matches: () => true};
        const n = mode === 'partial' ? 7 : data.length;
        output.push(...data.subarray(0, n)); return n;
    },
    write_all_async(data, priority, cancel, callback) {pending.push({data, callback});},
    write_all_finish() {},
};
const writer = new InputWriter(stream, null, error => {throw error;});
writer.send(10, bytes(40, 1)); assert(output.length === 40 && pending.length === 0, 'fixed idle fast write');
mode = 'partial'; const scratch = bytes(40, 2); writer.send(10, scratch, 0, 0, true); scratch.fill(99);
assert(writer.activeBytes.length === 33 && pending.length === 1, 'partial tail retained');
writer.send(14, bytes(81, 3)); writer.send(11, bytes(40, 4));
assert(fast === 2 && writer.queue.length === 2, 'text and later fixed command cannot overtake partial');
while (pending.length) {const p = pending.shift(); output.push(...p.data); p.callback(stream, {});}
assert(output.join() === [...bytes(40, 1), ...bytes(40, 2), ...bytes(81, 3), ...bytes(40, 4)].join(), 'exact byte ordering');
mode = 'blocked'; writer.send(10, bytes(40, 5)); writer.send(14, bytes(65, 6));
while (pending.length) {const p = pending.shift(); output.push(...p.data); p.callback(stream, {});}
assert(output.slice(-105).join() === [...bytes(40, 5), ...bytes(65, 6)].join(), 'would-block fallback preserves framing');
let failure = 0; const bounded = new InputWriter(stream, null, () => failure++);
bounded.send(10, bytes(40, 0)); for (let i = 0; i < 300; i++) bounded.send(14, bytes(65, 0));
assert(failure === 1 && bounded.queue.length === 0 && bounded.closed, 'bounded backpressure failure');
print('PASS: fixed fast path, stable partial tail, variable payload ordering and bounded backpressure');
