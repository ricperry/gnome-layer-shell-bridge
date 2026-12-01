import {PaintPacer} from '../extension/paint.js';

function assert(condition, message) {
    if (!condition)
        throw new Error(message);
}
let nextSignal = 1;
const stageSignals = new Map();
globalThis.global = {stage: {
    connect(_signal, callback) { const id = nextSignal++; stageSignals.set(id, callback); return id; },
    disconnect(id) { stageSignals.delete(id); },
}};
const view = {layout: {x: 0, y: 0, width: 1024, height: 768}};
const actor = {
    surfaceId: 1, x: -1000, y: 10, width: 200, height: 80, views: [], redraws: 0,
    signals: new Map(), is_mapped: () => true,
    peek_stage_views() { return this.views; },
    connect(signal, callback) { const id = nextSignal++; this.signals.set(id, [signal, callback]); return id; },
    disconnect(id) { this.signals.delete(id); },
    queue_redraw() { this.redraws++; },
    emit(signal) { for (const [name, callback] of [...this.signals.values()]) if (name === signal) callback(); },
};
const acknowledgements = [];
const pacer = new PaintPacer({paintDone: (...args) => acknowledgements.push(args)});
pacer.request(actor, 7);
assert(stageSignals.size === 0 && actor.redraws === 0, 'offscreen client installed a recurring paint hook');
assert(actor.signals.size === 7, 'offscreen request lost bounded notification ownership');
actor.x = 10;
actor.views = [view];
actor.emit('stage-views-changed');
assert(stageSignals.size === 1 && actor.redraws === 1, 'visible transition failed to request paint');
for (const callback of [...stageSignals.values()]) callback(null, view);
assert(acknowledgements.length === 1 && acknowledgements[0][1] === 7, 'paint ACK missing');
assert(stageSignals.size === 0 && actor.signals.size === 0, 'paint acknowledgement leaked hooks');
actor.x = -1000;
actor.views = [];
pacer.request(actor, 8);
actor.emit('destroy');
assert(!stageSignals.size && !actor.signals.size, 'destroyed offscreen request leaked hooks');
pacer.destroy();
print('PASS: offscreen callbacks stay passive, visible paint ACKs once, destruction releases every signal');
