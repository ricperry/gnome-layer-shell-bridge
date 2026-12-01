import Clutter from 'gi://Clutter';
import {TouchBridge} from '../extension/touch.js';
const assert = (ok, message) => {if (!ok) throw Error(message);};
const commands = [], targets = [];
const sprite = {vfunc_set_current_actor: (...args) => targets.push(args)};
globalThis.global = {stage: {context: {get_backend: () => ({get_sprite: () => sprite})}}};
const a = {surfaceId: 7, touchRevision: 3, touchClient: 9, touchReady: true,
    touchRects: [[0, 0, 200, 80]], x: 100, y: 100, width: 200, height: 80};
const bridge = new TouchBridge({touchCommand: (...args) => commands.push(args)}, new Map([[7,a]]));
bridge.refresh = () => {};
const device = {get_device_type: () => Clutter.InputDeviceType.TOUCHSCREEN_DEVICE};
const event = (type, x, y, slot = 0, touch = true) => ({type: () => type, get_coords: () => [x,y],
    get_source_device: () => device, get_event_sequence: () => touch ? {get_slot: () => slot} : null,
    get_time: () => 100, is_pointer_emulated: () => false});
const enter = event(Clutter.EventType.ENTER, 120, 130);
assert(bridge.crossing(enter, {}) === Clutter.EVENT_STOP && targets.at(-1)[0] === a,
    'touch crossing must retarget only that sprite before native DOWN');
assert(bridge.crossing(event(Clutter.EventType.ENTER,120,130,0,false), {}) === Clutter.EVENT_PROPAGATE,
    'mouse crossing must keep native pick');
assert(bridge.crossing(enter, a) === Clutter.EVENT_PROPAGATE, 'nested crossing must terminate');
bridge.event(event(Clutter.EventType.TOUCH_BEGIN,120,130));
bridge.crossing(event(Clutter.EventType.ENTER,500,500), {});
assert(targets.at(-1)[0] === a, 'owned drag-out lost original sprite target');
bridge.event(event(Clutter.EventType.TOUCH_UPDATE,500,500));
assert(commands.length === 2 && commands[1][1].surfaceId === 7 && commands[1][3] === 400,
    'drag-out did not retain original client coordinates');
bridge.cancel(a);bridge.crossing(event(Clutter.EventType.ENTER,500,500),{});
assert(targets.at(-1)[0] === global.stage && bridge.contacts.size === 1, 'canceled contact lost tombstone');
const count = commands.length;bridge.event(event(Clutter.EventType.TOUCH_END,500,500));
assert(commands.length === count && bridge.contacts.size === 0, 'canceled contact delivered UP');
bridge.event(event(Clutter.EventType.TOUCH_BEGIN,500,500,1));
const n = targets.length;
bridge.crossing(event(Clutter.EventType.ENTER,120,130,1),{});
assert(targets.length === n, 'outside-started native gesture was retargeted on entry');
bridge.event(event(Clutter.EventType.TOUCH_END,120,130,1));
assert(bridge.passthrough.size === 0, 'native contact marker leaked');
print('PASS: touch sprite exclusion, independent mouse pick, drag owner, cancellation tombstone and native gesture entry');
