# Private helper interface

`bridge-helper [--socket NAME] [--width 1..4096] [--height 1..4096] [--interactive] [--host-display NAME] [--output NAME X Y WIDTH HEIGHT PIXEL_WIDTH PIXEL_HEIGHT SCALE120]... [--default-output NAME]`

Defaults: `layer-shell-bridge-0`, 1920, 1080. A socket basename is resolved under
`XDG_RUNTIME_DIR` by libwayland. Startup fails if the socket cannot be acquired.
With `--host-display`, the helper opens a no-surface native Wayland connection only while private keyboards exist, solely for the original keymap/repeat settings. Without it, there is no native connection or keyboard capability. SIGINT/SIGTERM terminate its
event loop, disconnect clients and unlink the socket. stdout must be a pipe.
Loss of its reader terminates the helper, including while idle. Writes are
nonblocking with a queue bounded to three maximum frame sizes; exceeding the
queue terminates the display. stderr contains human-readable diagnostics only in production; test-only instrumented copies may add timing counters.

Each stdout record is a fixed 40-byte header followed immediately by its length-framed payload (pixels for an image, structured metadata for interactive state). Integers are little-endian 32-bit. Stream reads can split anywhere;
the consumer must collect the exact header and payload lengths.

| Offset | Field | Meaning |
| --- | --- | --- |
| 0 | 4 bytes | ASCII `LSB1` |
| 4 | unsigned | Helper-local surface ID |
| 8 | signed | Global logical x (legacy single output starts at zero) |
| 12 | signed | Global logical y (legacy single output starts at zero) |
| 16 | unsigned | Pixel buffer width |
| 20 | unsigned | Pixel buffer height |
| 24 | unsigned | Logical actor width |
| 28 | unsigned | Logical actor height |
| 32 | unsigned | Payload byte length |
| 36 | unsigned | 0 = replace image/geometry; 1 = remove surface |

Image records contain tightly packed **premultiplied RGBA8888** pixels, top row
first, length `pixel_width * pixel_height * 4`, maximum 16 MiB. Wayland
ARGB/XRGB words are explicitly converted to RGBA byte order. XRGB alpha becomes
255. A remove record has zero dimensions and no payload. Repeated remove
records are harmless. IDs are unique during a helper's lifetime; restarting
the helper creates a new ID namespace and the extension first clears actors.

In standalone LSB1, frame callbacks complete after copying/queueing. In
interactive LSB2, buffer release still follows the helper copy, but requested
frame callbacks wait for a matching Shell after-paint acknowledgement. Neither
is physical presentation feedback. No surface pixels are retained by the helper after
transmission. The server consumes the latest pending buffer on each attach
commit; a commit without an attach changes protocol state but does not resend
an old image. Committed viewport/input state can therefore change without resending pixels. Clients retain and reuse released buffers for their next image update.

## Interactive transport

The extension passes `--interactive` and owns both subprocess pipes. Omitting
that flag preserves the LSB1 capture interface above and advertises no seat.
Interactive records use the same 40-byte header, with magic **LSB2** and the
following record types in the field at offset 36. All records are length framed;
unknown types and invalid lengths terminate the extension's helper connection.

| Type | Meaning |
| --- | --- |
| 0 | Image, with the same geometry and premultiplied RGBA payload as LSB1. |
| 1 | Remove a surface/image/cursor cache entry; no payload. |
| 2 | Committed surface state. Header x/y and logical width/height describe placement. Pixel dimensions are zero. |
| 3 | Cursor or unroled committed surface image. Same pixel payload and logical dimensions as type 0; never displayed as an overlay. Zero dimensions/length remove its cached image. |
| 4 | Cursor selection. ID selects the cursor surface, x/y are the signed logical hotspot, and offset 16 holds mode 0 = host default, 1 = hidden, 2 = custom surface. No payload. |
| 7 | Popup grab: ID is the mapped topmost grabbing popup; offset 8 is its root layer ID. Payload lists mapped owner-tree IDs as unsigned words in stacking order. ID zero with no payload ends the grab. |

Type 2 payload starts with four unsigned words: **revision, pointer eligible,
infinite region, rectangle count**, followed by `count` rectangles, each four
words `(signed x, signed y, unsigned width, unsigned height)`. Booleans are 0/1.
Regions use surface-local logical coordinates and are clipped to the supported
4096-square surface extent. At most 2048 nonoverlapping rectangles are sent.
Infinite means the complete logical surface; zero rectangles with infinite=0
means empty. Region objects are copied when `set_input_region` is requested and
the copied state applies on `wl_surface.commit`, independently of pixels.

Pointer eligibility requires a mapped layer or popup surface and at least one live `wl_pointer`
resource owned by its client. A passive client such as wob remains click-through
even though Wayland's initial input region is infinite. The seat currently
advertises independent pointer and touch capabilities and, when a native host display was provided, keyboard capability. Pointer subscription, committed region or
geometry changes publish effective state; identical commits and pixel-only
updates do not change its revision or send redundant metadata. Input regions
change Clutter picking, so holes reach the native surface underneath without
synthetic reinjection.

Shell sends **40-byte LSI2** command headers on stdin. Text command 14 appends its bounded length-framed payload; all other commands are fixed-size. Words following the magic:

| Offset | Field |
| --- | --- |
| 4 | Type: 1 motion, 2 button, 3 axis, 4 focus-only, 8 default-output selection. |
| 8 | Helper surface ID; zero clears pointer focus for types 1/4. |
| 12 | Committed state revision observed by Shell. |
| 16 | Event timestamp in milliseconds. |
| 20, 24 | Signed surface-local x/y in Wayland 24.8 fixed point. |
| 28 | Button evdev code, axis orientation (0 vertical, 1 horizontal), or output index for type 8. |
| 32 | Button state (0 released, 1 pressed), or signed axis value in 24.8 fixed point. |
| 36 | Axis source (0 wheel, 1 finger, 2 continuous, 3 wheel tilt), with bit 8 set for axis stop. |

The helper validates live target, eligibility, revision and region before a new
focus/press. It generates Wayland serials and routes only to the owning client's
pointer resources. Each subscribed resource receives its own protocol events;
late resources receive enter before later events. Focus-only commands do not
synthesize motion. Motion coalescing is restricted to adjacent unsent commands
for the same ID and revision. Shell's command queue is bounded to 256 records.
Backlog overflow closes the private display rather than retaining stale input.

An implicit button grab keeps motion and releases on their original live
surface even outside the region or after a region revision. Other targets cannot
take over the grab. Releasing all buttons, unmapping/destroying the layer,
destroying its last pointer resource or disconnecting its client clears the
grab. Helper IDs never repeat within a process, and extension generation guards
invalidate every callback/queue across helper restarts.

While buttons are down, Shell installs a temporary transparent pointer-capture
actor covering its stage, routing motion/releases to the original actor. It
takes no stage grab and changes no keyboard focus. Effective region changes
request one Clutter relayout to invalidate its cached picking; idle surfaces
schedule no further work. Wheel discrete/smooth pairs are filtered to the same
single v5 event stream used by Mutter (discrete for wheels, smooth for fingers
and continuous sources).

A popup grab keeps capture across button releases and hit-tests only its
committed owner-tree regions in reverse stacking order. A dismissing outside
press and its matching release are swallowed; physical button capture remains
until release even if the menu ends meanwhile. **Command 12** dismisses the
menu tree only if ID/revision match the live topmost popup. It is distinct from
output selection (8) and keyboard commands (9–11). Record 7 follows the new
popup's image/state/keyboard metadata, so every referenced ID exists before
capture/focus is installed. Named opcode allocations live in
`src/bridge-protocol.h` and `extension/protocol.js`.

`set_cursor` validates the focused client's pointer-enter serial and permanent
surface role. Cursor buffer changes apply on their own surface commits;
`set_cursor` never commits pending attachments. Shell retains custom images,
places a nonreactive cursor actor at pointer minus hotspot, and uses the input
actor's `Clutter.CursorType.NONE` to hide the host cursor. Leaving the overlay,
destruction and disable restore the normal host cursor. A null cursor explicitly
hides it while that client owns pointer focus.

Limits include 64 live surfaces, 128 pointer resources, 64 MiB of current image
pixels and 2048 rectangles per region. Pixel output retains the existing queue
limit of three maximum frames. No recurring bridge timer is used. The helper
retains dimensions/regions, not transmitted pixels; Shell keeps current textures.
Loss of either interactive pipe closes clients and unlinks the private display.

Layer and popup configure queues each retain at most 32 unacknowledged serials;
exceeding the cap disconnects the offending client. Live positioners are capped
at 128 and authentic press tokens at 64. Positioners are copied when creating
or repositioning a popup; later edits/destruction cannot mutate a scheduled
configuration. Dismissal proceeds deepest-first.

## Outputs and fractional viewport metadata

Each repeated `--output` consumes eight separate argv values. Connector names
are never split on punctuation. At most 16 distinct connectors are accepted.
X/Y are signed global logical coordinates (-32768..32768); dimensions are
positive and at most 32768. Pixel dimensions describe the native display image;
WIDTH/HEIGHT define logical placement. SCALE120 is a numerator over 120,
from 120 through 960. The first output is the default unless
`--default-output NAME` selects another. Omitting output arguments synthesizes
BRIDGE-1 at the origin using legacy width/height and scale 1.

Each wl_output advertises its native pixel mode, global logical origin, stable
connector name and rounded-up integer scale. Interactive LSB2 additionally
advertises fractional-scale-v1 and viewporter. Standalone LSB1 preserves its
existing capture interface and does not advertise those two protocols.

**LSB2 type 5** carries viewport metadata: header global x/y, full texture pixel
width/height and logical destination size; exactly 16 payload bytes contain
source x, y, width, height as signed 24.8 fixed-point buffer-pixel coordinates.
Shell retains the full uploaded texture in a nonreactive child, positions/scales
it inside the clipped logical surface, and keeps input regions logical.
Bufferless crop, destination and integer-scale commits reuse that texture.
Identical metadata is suppressed; no extra source pixels are retained in C.

**LSI2 type 8** selects the null-output default. Offset 28 is the zero-based
`--output` argument index; other fields are ignored. Explicit-output surfaces
retain their connector. Default changes send surface leave/enter, preferred
fractional scale and layer configure events, then publish global placement
without disconnecting clients. Shell sends changes only when the focused
fullscreen window's main monitor changes, or focus leaves fullscreen and falls
back to primary. Topology, primary or output-scale changes restart the helper;
clients reconnect and explicitly reselect connector names afterward.

## On-demand keyboard transport

LSB2 record type 6 carries keyboard readiness. Header offsets 16/20/24/28 are
keymap generation, layout count (max 32), committed keyboard mode (0 or 2), and
ready boolean. The payload is the original keymap's NUL-terminated layout names,
including empty names, bounded to 4096 bytes. Readiness requires a mapped
on-demand surface, an owning keyboard resource and a validated native XKB keymap
with host repeat settings. It is independent of pointer eligibility.

LSI2 command 8 remains P3 default-output selection. Keyboard commands are:

| Type | Fields |
| --- | --- |
| 9 | Focus ID/revision; offset 28 is the observed keymap generation. ID zero leaves focus. |
| 10 | Key ID/revision/time; offset 28 evdev code (0..767), offset 32 pressed boolean. |
| 11 | Modifier ID/revision; offset 16 layout group; offsets 28/32/36 pressed, latched, locked Clutter real-modifier masks. |

The helper maps named real modifiers through the actual XKB keymap, validates
focus/revision/generation, generates serials and delivers only to the owning
client. Up to 64 keyboards and 256 simultaneously delivered keys are retained.
A keymap change first releases/clears focus, forwards the new map/repeat settings,
and republishes readiness/revision. Focus leave first releases held keys, resets modifiers and invalidates the text session. A late keyboard resource receives the current enter key list and modifiers before subsequent events. Geometry/region changes reject stale new presses, while releases of delivered keys and modifier cleanup retain the live focus/identity lifetime. Host/client/helper lifetime guards prevent
queued keys from reaching replacement surfaces. No recurring keyboard timer is
used in Shell or the helper. The demo's client-side repeat timer runs only for
a held repeatable key while focused.

## Bounded updates and paint scheduling (REQ-001 / REQ-008)

Interactive output retains at most one replaceable, entirely unsent full image
per surface between same-surface metadata/lifecycle barriers. Replacement is
O(1), preserves the queue position and never changes a partially written record.
Metadata for other surfaces does not invalidate that slot. Surface destruction
and unmap detach slot references before freeing state. The existing three-max-
image byte cap remains, with an additional cap of 1024 queued records. Overflow
terminates the private display instead of accumulating work. LSB1 remains FIFO.

**LSB2 type 8 (PATCH)**: header x/y are native buffer-pixel offsets; pixel
width/height describe the existing complete canvas; logical width/height fields
instead carry patch pixel width/height. Payload is packed premultiplied RGBA,
exactly patch_width × patch_height × 4 bytes, at most 256 KiB. Source damage_buffer
requests are unioned into one clipped box and consumed on every commit. A patch
is used only for an existing same-size/same-format canvas, at most half its area,
with no queued output. Surface-coordinate damage, missing/empty damage, resize,
format changes, cursor images and backpressure use full images. A full current
buffer supersedes queued patches safely; disjoint patches are never dropped in
favor of another patch. No helper source-pixel cache is needed. As before,
images are consumed on attach commits; bufferless commits update state only.

**LSB2 type 9 (PAINT)**: ID identifies the surface, offset 16 contains a nonzero
cookie, no payload. The marker follows committed image/state records. A maximum
of 64 callback resources per surface is split into uncommitted, ready and one
inflight batch. Further commits do not add more markers while one is inflight.
**LSI2 command 13 (PAINT)** returns ID, cookie at offset 28 and paint timestamp
milliseconds at offset 16. Only matching live mapped surfaces complete that
batch. Requests made after its commit cannot accidentally join it.

Shell subscribes to StageView after-paint only while visible requested surfaces
are pending. Offscreen requests wait on bounded actor geometry/mapping/view
notifications; unrelated game paints cause no recurring bridge work. Returning
onscreen schedules one paint. Removal, disable and helper generation changes
clear all hooks and cookies. after-paint is a repaint-scheduling hint, not proof
of physical scanout. Unchanged surfaces without frame requests schedule nothing.

The reader uses bounded asynchronous buffered fills/read-ahead. Texture updates
reuse current content and native textures, applying patches in place. No forced
GC or polling is used; a large input buffer shrinks toward 4096 bytes after the
last surface, preserving already-buffered data. EOF between records is normal;
EOF inside a header/payload is a truncated transport and closes the connection.

## Independent text and touch (REQ-007)

LSB2 record10 TEXT uses surface ID, x=text resource ID, y=session epoch,
pixel width=observed client commit serial, pixel height=flags (enabled1,
surrounding2, cursor rectangle4), logical width=hints and height=purpose.
Its payload has seven little-endian words: cursor, anchor, rectangle x/y/w/h,
text_change_cause; then NUL-terminated UTF-8 surrounding text (max4000 bytes).
The session epoch changes on enable/focus/external-edit invalidation.

LSI2 command14 TEXT has surface/revision, time=observed serial, detail=text
resource ID, value=session epoch and extra=payload size. Payload starts with
op/a/b words: 1=preedit (a/b UTF-8 cursor/anchor or -1), 2=commit string,
3=delete surrounding (a=before bytes,b=after bytes), 4=done. Operations1/2
append NUL-terminated UTF-8. The bounded payload is framed after the fixed
40-byte command. Focus/resource/epoch and UTF-8 boundaries are validated.

LSB2 record11 TOUCH uses surface ID, global x/y, pixel width=region revision,
pixel height=eligible, logical width/height=surface size. The payload is
infinite/count/subscription epoch (three words), followed by count signed-x/y,
unsigned-w/h rectangles. LSI2 commands15 DOWN,16 MOTION,17 UP,18 CANCEL use
surface/revision/time, 24.8 local coordinates, detail=contact ID and
extra=subscription epoch. DOWN requires current region revision and epoch;
existing contacts permit geometry changes while retaining target identity.
Replacement subscriptions reject queued old DOWNs.

The input writer completes an idle fixed-size command synchronously when the
pipe is writable; partial/blocked suffixes are copied into owned queue memory.
Variable text records and pending writes always use the same ordered writer.
No command can overtake an in-flight prefix or reuse its scratch storage.


Touch subscription changes advance the owning client's subscription epoch, cancel
its existing contacts and republish its mapped surfaces. Region/geometry changes
advance region revision: queued old DOWNs are rejected, while existing contacts
retain their original target through movement and region edits. Unmap, surface
loss, resource loss, helper replacement and disable cancel owned contacts.
Shell installs touch capture and its synchronous sprite ENTER filter only while
subscribed mapped surfaces or contacts require them. Each touch sprite is
retargeted before native wl_touch delivery; the mouse pick remains independent.
Pointer-emulated events from owned contacts are suppressed once. Passive contacts
continue on their original native path. Maps and filters are cleared on teardown.

The text session is separate from region revision and keyboard keymap generation.
Client enable/disable is double-buffered until text-input commit; surface focus
loss and external-edit cause invalidate the epoch and clear preedit. Shell's
InputFocus adapter translates UTF-8 byte offsets to/from Clutter character offsets
and places candidate UI from the surface's global cursor rectangle. Responses
carry the active resource/epoch and the observed client serial for done; stale
session responses are ignored. Only one enabled resource is active at a time.
Host selection changes, helper loss and disable remove text callbacks and the
bounded pending done idle. There is no recurring text timer while inactive.

## Verification references

[VERIFICATION.md](VERIFICATION.md) records supported public behavior and retained
milestone outcomes. [tests/perf/README.md](tests/perf/README.md) describes the
portable isolated fixtures, exact all-record queue counters, frozen-budget
comparisons, direct wait counters and their measurement limits. Instrumentation
is applied only to matching copied source/package trees; shipped transport
records contain no benchmark counters.


## Public-source artifact scope

The frozen `req-007.zip` SHA recorded in VERIFICATION.md identifies the historical
C/Python/wob performance artifact. A locally rebuilt public package additionally
contains LICENSE, COPYING.NOTICE and THIRD_PARTY_NOTICES, so its ZIP hash differs.
That packaging change is not a new performance measurement. The native Rust
example uses the public Wayland socket and standard protocol interfaces; it does
not consume LSB/LSI directly. Rust functional coverage is recorded separately.
