# Production requirements

P1 is the highest priority and applies to every milestone. Priority numbers give
the proposed work order for the next goal session. Requirement IDs can be used
to track work if that order changes.

The GNOME Shell 51 proof of concept renders click-through overlays on the primary
monitor using shared memory. The reference clients are unmodified `wob` and the
GTK demo, whose main window stays on the desktop display. [Current scope](README.md#scope) · [Client integration](INTEGRATION.md) · [Helper transport](TRANSPORT.md)

### P1 · Keep the bridge lightweight (REQ-001)

Keep the passive path event-driven. An unchanged overlay should require no
recurring bridge redraw, texture upload or input forwarding. Unused interactive
features should stay idle. Keep blocking work off the Shell main loop, bound
queued work and memory, and release resources when clients exit.

**Acceptance.** On the same Fedora/GNOME machine, record fullscreen frame times
with the extension disabled, then with the current bridge idle and serving
occasional `wob` updates. Record Shell and helper CPU, idle wakeups, memory over
time, and p95/p99 frame times. Use repeated baseline runs to set overhead budgets
before testing a candidate. Repeat the matched workloads for each milestone,
adding active input or animation when relevant. Check that repeated connect,
show and disconnect cycles do not produce steadily growing memory or queues.

### P2 · Route input to the owning client and surface (REQ-002)

Give Shell a way to receive committed input regions from the helper and return
events for the surface that received them. Preserve the existing passive
clients and distinguish surfaces across helper restarts.

**Acceptance.** Existing rendering, click-through, rename and cleanup checks
pass. With two clients and multiple surfaces, each event reaches its intended
surface exactly once. Destroying a surface, disconnecting a client or restarting
the helper clears its event targets. A replacement surface never receives a
queued event from its predecessor.

### P3 · Support multiple outputs and fractional scaling (REQ-003)

Allow explicit output selection and define how an overlay follows the intended
fullscreen application when the client leaves the output choice to the bridge.
Use the same logical coordinates for drawing and hit testing.

**Acceptance.** Check placement, edge margins and text sharpness at 100%, 125%
and 150%, including two monitors at different scales and a secondary monitor
to the left of the primary. Move the fullscreen app between monitors, change
the primary and unplug the selected output. Verify the documented placement
and reconnect behavior in each case.

### P4 · Make one fullscreen mute button clickable (REQ-004)

This is the first interactive milestone. Honor committed `wl_region` additions
and subtractions in `wl_surface.set_input_region`. An empty region passes
clicks through. A null region restores the entire surface as the input area.
Support `wl_seat` and `wl_pointer` for enter, leave, motion, buttons, scroll
and cursor changes, with surface-local coordinates and valid event serials.

**Acceptance.** On one monitor, a click inside the button toggles mute exactly
once. A click one logical pixel outside the region reaches the fullscreen game
exactly once. The game keeps keyboard focus throughout. Check that region edits
take effect on commit and that dragging out of the button still delivers the
release. Disconnecting mid-press releases the grab. Repeat the hit tests at
mixed scales once REQ-003 is available.

### P5 · Let the user enter and leave chat (REQ-005)

Provide a user-invoked shortcut that works when a fullscreen game has locked
the pointer. Support layer-shell `on_demand` keyboard focus and
`wl_keyboard` keymaps, focus transitions, keys, modifiers and repeat settings.

**Acceptance.** Open chat over a pointer-locked game and type a message. Only
chat receives the text. Dismiss chat and immediately resume game input. Repeat
with a key held, a client crash, helper exit and extension disable. Check for
stuck keys, modifiers and grabs. If the user switched windows in the meantime,
keep focus on their newly selected window.

### P6 · Support menus for clients that need popups (REQ-006)

Parent `xdg_popup` menus to their layer surface and handle positioning, grabs
and dismissal. **Acceptance.** A selected client's menu opens beside its
control, stays usable at monitor edges and closes cleanly when dismissed or
when its parent disappears.

### P7 · Support input methods and touch when a client needs them (REQ-007)

Track these capabilities independently. **Text acceptance.** Through
`text-input-v3` and the host input method, compose, commit and cancel text in
a non-Latin input method. Candidate UI follows the text field and closes on
focus loss. **Touch acceptance.** With `wl_touch`, verify contact coordinates,
identity and down/motion/up/cancel handling. A tap activates its target once
and disconnecting leaves no active contacts.

### P8 · Evaluate frame pacing and GPU buffers for animated clients (REQ-008)

For a selected animated overlay, measure frame delivery through Shell. A frame
queued by the helper is still awaiting presentation. Retain the shared-memory
CPU path. Evaluate DMA-BUF import and synchronization when the measured
workload warrants it.

**Acceptance.** Compare cadence, latency, CPU/GPU cost and queue growth for
the same scene on the same hardware, including a slow consumer. If a DMA-BUF
path is introduced, verify buffer lifetime, synchronization and shared-memory
fallback when import is unavailable. Tie performance claims to those measurements.

For the next session, start with the P1 baseline. The first end-to-end input
demonstration is REQ-004 on one monitor using the routing from REQ-002. Record
which clients and environments each result covers. Discord compatibility needs
a separate test with its overlay-capable client.
