import {OverlayPresentation} from '../extension/presentation.js';

const assert = (ok, message) => { if (!ok) throw Error(message); };
const outputs = [{x: 0, y: 0, width: 1920, height: 1080},
    {x: -1280, y: 100, width: 1280, height: 720}];
let count = 2; // References held by other Shell features must survive ours.
let acquired = 0, released = 0, redraws = 0, failRedraw = false;
const compositor = {
    disable_unredirect() { count++; acquired++; },
    enable_unredirect() { count--; released++; },
};
const stage = {queue_redraw() {
    redraws++;
    if (failRedraw) throw Error('injected redraw failure');
}};
function actor(x = 30, y = 30) {
    let next = 1;
    return {x, y, width: 300, height: 100, mapped: true, opacity: 255,
        signals: new Map(),
        is_mapped() { return this.mapped; },
        // Deliberately no stage views: first image must not need prior paint.
        connect(name, callback) { const id = next++; this.signals.set(id, [name, callback]); return id; },
        disconnect(id) { this.signals.delete(id); },
        emit(name) {
            for (const [signal, callback] of [...this.signals.values()]) {
                if (name === signal) callback();
            }
        },
    };
}
const bridge = new OverlayPresentation(compositor, stage, outputs);
const a = actor(), b = actor(-100, 120);
bridge.add(a);
bridge.add(a);
bridge.add(b);
assert(count === 2, 'metadata-only actors inhibited idle scanout');
a._pixels = [300, 100];
bridge.update();
assert(count === 3 && acquired === 1 && redraws === 1, 'first image failed to request compositing before paint');
b._pixels = [300, 100];
bridge.update();
assert(count === 3 && acquired === 1, 'overlapping overlays acquired duplicate references');
for (let i = 0; i < 20; i++) bridge.update();
assert(redraws === 1, 'stationary overlay caused recurring redraws');
a.mapped = false;
a.emit('notify::mapped');
assert(count === 3, 'unmapping one overlay released another overlay reference');
b.x = -1580; // Right edge exactly touches the left output: no intersection.
b.emit('notify::x');
assert(count === 2 && released === 1 && redraws === 2, 'last offscreen image failed to release/redraw');
b.x++;
b.emit('notify::x');
assert(count === 3 && acquired === 2, 'partial overlap on negative-origin output failed');
b.opacity = 0;
b.emit('notify::opacity');
assert(count === 2, 'transparent actor retained reference');
b.opacity = 255;
b.emit('notify::opacity');
b.height = 0;
b.emit('notify::height');
assert(count === 2, 'zero-sized actor retained reference');
b.height = 100;
b.emit('notify::height');
bridge.remove(b); // Protocol destroy/unmap; the other actor remains unmapped.
assert(count === 2 && !b.signals.size, 'explicit removal leaked a reference or signals');
a.mapped = true;
a.emit('notify::mapped');
a.emit('destroy'); // Independent actor destruction, before unrelated callbacks.
assert(count === 2 && !a.signals.size, 'actor destroy leaked a reference or signals');
bridge.destroy();
bridge.destroy();
assert(count === 2 && acquired === released, 'repeated shutdown unbalanced another feature reference');

// A failed rendering callback after acquiring must still be releasable on stop.
const failed = new OverlayPresentation(compositor, stage, outputs);
const c = actor();
failed.add(c);
c._pixels = [300, 100];
failRedraw = true;
try { failed.update(); } catch (error) { assert(error.message === 'injected redraw failure', 'unexpected error'); }
assert(count === 3, 'failed redraw lost ownership of acquired reference');
failRedraw = false;
failed.destroy();
assert(count === 2 && !c.signals.size && acquired === released, 'failed callback cleanup leaked reference/signals');
c.emit('notify::mapped');
assert(count === 2, 'stale callback reacquired after stop');

// Re-enable/restart receives fresh ownership, with no reference while idle.
const restarted = new OverlayPresentation(compositor, stage, outputs);
restarted.add(c);
assert(count === 3, 'restart failed to acquire visible image');
restarted.destroy();
assert(count === 2 && acquired === released, 'restart/disable leaked reference');
print('PASS: first image before paint, output overlap, idle redraws, multiple surfaces, lifecycle and callback failure cleanup');
