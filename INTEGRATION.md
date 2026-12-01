# Add a separate overlay display to your application

Add an **Overlay Wayland display** setting to route an app-drawn HUD, chat
preview, or other click-through overlay to GNOME. The main window keeps its
desktop connection. The overlay renderer opens a second connection using the
selected name and draws through standard Wayland layer-shell and shared memory.
System notifications follow a separate path through the desktop notification daemon.

With the extension already enabled in a test GNOME 51 session, run from this
checkout to show **Test message #1** for three seconds.

```sh
make build-rust-demo
build/rust-demo-target/debug/rust-demo-overlay --display layer-shell-bridge-0 --counter 1
```

Substitute the extension's configured name if different. To try a complete GTK
window with an independent overlay display setting, run `make rust-demo`. Build and
session prerequisites are in the [README](README.md#gtk-demo).

## Engineering evaluation entry point

For a separate overlay connection in a desktop application, start with the
[native Rust controller and renderer](examples/rust-demo/README.md). Build with
`make build-rust-demo`, enable the bridge, then run
`build/rust-demo-target/debug/rust-demo`. The controller stays on the desktop;
its renderer opens only the explicitly selected overlay Unix socket. The
[C/Python reference pair](README.md#cpython-reference-demo) remains available.

For a Discord engineering evaluation, an independently written protocol client
can implement the upstream Wayland interfaces described below. Copying or
adapting this project's demo implementation uses **GPL-3.0-or-later** code;
see [COPYING.NOTICE](COPYING.NOTICE). This guide makes no claim about Discord's
private implementation, product plans or compatibility with this bridge.

Prototype with a small SHM surface and the selected socket before wiring a
shipping renderer. The bridge supports CPU shared-memory ARGB/XRGB buffers,
not DMA-BUF import. A renderer that only produces GPU buffers needs an explicit
SHM/readback fallback or a separately implemented and validated import path;
measure that copy cost on the intended workload. Keep native windows on the
normal display and report overlay failure without disrupting the main app.

A sandboxed process must be able to see and connect to the selected external
Unix socket in its runtime namespace. In Flatpak, verify access to this custom
socket explicitly; ordinary desktop Wayland permission is not a demonstrated
integration with the bridge. No portal or sandbox permission is granted by
this repository. Keep any required access narrowly scoped and test the actual
packaging environment.

Shipping QA must cover the actual client, GNOME version, graphics hardware and
buffer formats: passive/pointer/touch/keyboard ownership, held keys and focus
loss, IME preedit/candidates, locked games, multiple clients, mixed-scale and
left/right monitors, hotplug/reconnect, slow consumers and disconnect during
input. Re-run matched overhead tests on that hardware. The retained acceptance
is a GNOME 51 evaluation on the documented machine, not certification of an
external application's overlay. The compiled-helper ZIP is a manual-install
package, not an extensions.gnome.org submission.

## Offer an overlay-only setting

For an app that already renders overlays, an **Automatic** choice can preserve
its current behavior. Use a custom name only when the user selects one. The
native Rust GTK demo pre-fills `layer-shell-bridge-0`. [Rust controller source](examples/rust-demo/src/controller.rs)

The custom name must match **Overlay Wayland display** in the extension's
preferences (`gnome-extensions prefs layer-shell-bridge@local`). The extension
uses a socket basename under the session's `$XDG_RUNTIME_DIR`, such as
`my-overlays`. Pass the name as one string, including any spaces or Unicode.
A sandboxed renderer needs access to that socket from inside its sandbox.
[Extension name validation](extension/displayName.js)

The extension starts listening on a saved name when the user next enables it.
After a rename, turn the extension off and back on, update the app's setting,
and reconnect the renderer. [Extension setup](README.md#set-the-overlay-display)

## Route an existing overlay subprocess

If your app launches a layer-shell client such as `wob`, set `WAYLAND_DISPLAY`
in the child's environment. Remove `WAYLAND_SOCKET` from that copy because its
inherited file descriptor takes precedence over a display name.

This Python example runs from the checkout after enabling the extension and
installing `wob` on PATH. The example uses the installed `wob` executable from PATH.

```python
import os
import subprocess
import time

def start_overlay(display, argv):
    env = os.environ.copy()
    env["WAYLAND_DISPLAY"] = display
    env.pop("WAYLAND_SOCKET", None)
    return subprocess.Popen(argv, env=env, stdin=subprocess.PIPE, text=True)

overlay = start_overlay(
    "layer-shell-bridge-0",  # Substitute the app's saved setting.
    ["wob", "-c", "tests/headless/wob.ini"],
)
try:
    overlay.stdin.write("65\n")
    overlay.stdin.flush()
    time.sleep(3)  # Keep wob's input open while the bar is visible.
finally:
    overlay.terminate()
    try:
        overlay.communicate(timeout=3)
    except subprocess.TimeoutExpired:
        overlay.kill()
        overlay.communicate()
```

The sleep keeps the 65% bar visible in this terminal example. In a GUI, handle
timeouts and child exits asynchronously, and reap the child when the app
closes. The GTK demo passes the setting through its renderer's own `--display`
argument. [C/Python reference subprocess implementation](scripts/demo.py)

## Connect natively inside an existing process

Create a second `wl_display` connection for the overlay. Leave the toolkit's
desktop connection alone. [src/demo-overlay.c](src/demo-overlay.c) is a small
raw Wayland reference client showing registry discovery, configuration and shared-memory
drawing. The native Rust implementation starts at
[args.rs](examples/rust-demo/src/args.rs) for explicit socket selection and
[overlay/mod.rs](examples/rust-demo/src/overlay/mod.rs) for the protocol client.
Both are dedicated renderer processes; the controller has its own native display. The [Makefile](Makefile)
generates client headers and protocol code from the
[layer-shell XML](protocols/wlr-layer-shell-unstable-v1.xml). It also links
generated xdg-shell types for the advertised v3 popup path. Layer-parented and nested popup roles are supported; xdg toplevels remain on the desktop display.

`wl_display_connect(name)` selects an explicit name, but an inherited
`WAYLAND_SOCKET` still takes precedence. The demo can unset that variable because
it is a dedicated child. In an already running GUI, avoid changing process-global
environment variables to select displays. If necessary, connect a Unix socket
explicitly to the chosen runtime path and use `wl_display_connect_to_fd(fd)`.
libwayland takes ownership of that connected fd. See the
[libwayland connection API](https://wayland.freedesktop.org/docs/html/apb.html).

Wayland objects belong to the connection that created them. Create the registry,
surfaces, layer roles and buffers on the overlay connection. Service that
connection in your event loop or a dedicated thread so waiting for a configure
event cannot freeze the main window. Destroy its objects and disconnect when
the overlay closes.

## Follow the supported handshake

Require `wl_compositor`, `wl_shm` and `zwlr_layer_shell_v1` for this rendering
path. The helper advertises compositor and layer-shell v4, plus `wl_output` v4
describing each active connector. Binding `wl_output` is optional for a client
using a null output. For each interface, bind the lower of the server's
advertised version and the version your client supports.

1. Create a fresh `wl_surface` and assign its layer-shell role before attaching
   a buffer or committing. Choose `LAYER_OVERLAY`, usually with a null output.
2. Set size, anchors and margins. For passive/pointer overlays use keyboard interactivity `NONE` and exclusive
   zone `0` or `-1`. An explicit empty input region expresses a passive surface.
3. Commit without a buffer, dispatch until `configure`, acknowledge its serial,
   and allocate/draw a supported buffer for the configured size.
4. Attach the buffer, damage and commit. Continue handling configuration, buffer
   release, frame callbacks and disconnection. Reattach a buffer for each image
   update, and wait for `wl_buffer.release` before rewriting a busy buffer.

| Feature | Limit |
| --- | --- |
| Placement | Explicit connector selection or null output following the focused fullscreen window; primary fallback. Size, anchors and margins are logical. |
| Roles and input | Layer overlays with optional pointer/on-demand keyboard input, plus layer-parented xdg-shell v3 popups. Independent touch and text-input-v3 are supported. Ordinary windows and reserved panel space remain outside this display. |
| Buffers | `wl_shm` ARGB8888 with premultiplied alpha, or XRGB8888. DMA-BUF is unsupported. |
| Size and scale | 1–4096 pixels per dimension and at most 16 MiB per image. Integer buffer scale 1–8, or fractional-scale-v1 with a viewporter destination. |

The extension requests normal compositing while a committed, mapped overlay
image intersects an active output. This prevents Mutter 51's native onscreen
optimization from bypassing Shell chrome over a fullscreen or borderless game;
opening screenshot mode is not required. Ownership is shared across bridge
surfaces and released on the final unmap/destroy, offscreen transition, helper
exit/restart, or extension disable. There is no polling or periodic repaint.
GNOME 51's public GI unredirect API is compositor-wide, with no per-output
equivalent. A visible overlay can therefore affect scanout on other outputs.
The implementation follows [Shell's balanced modal unredirect ownership](https://gitlab.gnome.org/GNOME/gnome-shell/-/blob/51.1/js/ui/main.js)
and [Mutter's native onscreen eligibility check](https://gitlab.gnome.org/GNOME/mutter/-/blob/51.1/src/compositor/meta-compositor-view-native.c).

A zero requested width or height requires opposite anchors in that dimension.
Pixel updates incur a CPU copy and texture upload; bounded small damage can update a rectangle, and queued full frames can be superseded safely. Frame callbacks follow Shell paint and provide pacing. See the retained workload limits in [VERIFICATION.md](VERIFICATION.md). [Bridge source](src/bridge-helper.c)

For a clickable control, bind the advertised `wl_seat` pointer capability and
create a `wl_pointer` on the overlay connection. Set the desired input region
and commit it with the surface. Region add/subtract operations and null/full
versus empty behavior follow Wayland semantics. Without a pointer resource,
the bridge deliberately preserves passive click-through behavior. Regions use
logical surface coordinates, independent of buffer scale. Pointer events stay
on their owning client/surface; dragging outside retains release delivery.
Handle cursor-enter serials and use a separate committed cursor surface for
`set_cursor`. The bridge also offers keyboard capability when launched by Shell; touch capability is independent of pointer and keyboard resources.

## Popup menus

The interactive display advertises `xdg_wm_base`, `xdg_surface`,
`xdg_positioner` and `xdg_popup` up to **version 3**. This is a popup path for
overlay renderers; `xdg_toplevel` ordinary windows are rejected. Keep the main
toolkit's ordinary windows on the native display.

Create a fresh popup surface, obtain its `xdg_surface`, and create an
`xdg_popup` with null xdg parent. Assign it to the layer using
`zwlr_layer_surface_v1.get_popup` **before its initial commit**. For a nested
popup, supply the parent popup's `xdg_surface` directly. The parent must be
mapped. Positioner rectangles are relative to the parent's window geometry
and must lie inside it. Requested flip, slide and resize constraints apply in
that order against the parent's selected output.

Commit without a buffer first. Handle `xdg_popup.configure` followed by
`xdg_surface.configure`, acknowledge the latter serial, then attach and commit
the image. Acknowledgement and window geometry remain pending until commit.
Version 3 reposition sends `repositioned(token)`, popup configure and finally
xdg configure; acknowledge/commit before using the new placement. Reactive
popups receive changed constraints as their parent moves. Positioner parent-size
and configure hints are accepted; committed parent geometry determines bounds.

For a menu grab, pass the owning seat and an authentic pointer or touch **press** serial
delivered to that parent's tree. Press tokens are one-use, expire after five
seconds and retain only the newest 64 presses. A token from another client,
another layer tree, a release, or a previously consumed press is denied with
`popup_done`. Request the grab before mapping. Nested grabs must parent to the
current topmost grabbing popup. Destroy nested roles in reverse order.

The layer's keyboard mode is inherited. A `NONE` menu remains pointer-only;
an eligible `ON_DEMAND` menu temporarily focuses its topmost grabbing popup.
Outside click dismisses either menu; Escape dismisses a keyboard-focused menu
tree. Parent unmap/destruction,
client exit and helper restart remove images and release owned focus/grabs.
After `popup_done`, destroy the popup role, its xdg surface and its wl surface.
The demo's `--mute` mode provides a right-click example and prints stable
`POPUP_OPEN`/`POPUP_DONE` markers for lifecycle checks.

## Keep the main app usable when overlays fail

If the socket is missing, report the attempted name and let the user correct
it or enable the extension. If the socket connects but lacks layer-shell,
prompt them to check whether they entered their desktop display.

Disabling the extension or changing the monitor layout closes existing overlay
connections. Release the renderer's resources and open a fresh connection on
retry. Bound startup waits and retries so the main app stays usable.

## Verify the integration locally

Run the helper and demo checks from this checkout.

```sh
make check check-demo
```

Run `make rust-demo` with the extension enabled. `make demo` retains the original C/Python reference. Use its display field to check a
missing name, then the correct name.
Verify the main window remains usable in both cases. In your app, also test a
name containing spaces, a rename followed by extension disable/re-enable, and
disabling the extension while an overlay is visible. Reconnect using the new
name and confirm ordinary windows stay on the desktop display.

For automated Rust validation, `make check-rust-gnome` runs all four suites with the Rust selectors. `make check-gnome` retains the original C/Python clients and starts an isolated headless
GNOME profile and checks wob rendering, input pass-through, rename/reconnect and
cleanup. It needs the dependencies listed in
[Build and verify](README.md#optional-development-and-qa). The packaged suite validates unmodified wob, independent authored overlay clients, popup ownership and cleanup. `make check-chat` adds locked-game keyboard checks; `make check-p7` adds real Anthy and independent touch. Run equivalent lifecycle/render checks with your own client too.

## Outputs and fractional buffers

For native fractional rendering, bind `wp_fractional_scale_manager_v1` and
`wp_viewporter`, create one object of each for the surface, and listen for
`preferred_scale` (numerator over 120). Keep buffer scale at 1, set the viewport
destination to the logical configured size, and draw native buffer dimensions
rounded from logical size × preferred scale. Redraw when preferred scale
changes. Regions, pointer positions, margins and destination remain logical.
Viewport crop and destination state apply on commit, including commits without
a new attachment.

For explicit selection, bind `wl_output`, match its v4 `name` to the connector,
and pass that output to `get_layer_surface`. Null follows the focused fullscreen
window across monitors without disconnecting; a nonfullscreen focus uses the
primary. Layout, scale, primary or connector changes restart the helper and
disconnect clients. Reconnect and match the name again. Report or deliberately
reselect unavailable connectors instead of silently choosing another output.

Both native controllers offer a saved output selector and Refresh outputs button. Its
renderer accepts `--output CONNECTOR`; `--list-outputs` emits NUL-separated
connector names for discovery. Leaving selection automatic follows fullscreen.

## On-demand keyboard clients

Bind `wl_seat.get_keyboard`, request layer keyboard interactivity `ON_DEMAND`
(value 2), and commit it with the surface. Keyboard eligibility is independent
of pointer resources and input regions: chat may keep an empty click-through
region. The user invokes the configured shortcut (default Super+F10), selecting
the most recently mapped eligible surface on the focused output. The client
cannot activate itself. Exclusive keyboard mode remains unsupported.

Process the original XKB_V1 keymap FD and `repeat_info` before `enter`; key codes
are evdev codes, and clients generate their own repeats. Changed modifiers follow
the causal key event. Focus loss releases delivered held keys, resets modifiers
and sends `leave`. Treat `leave` as the end of text entry and stop repeats.
Keymap/layout changes dismiss chat; the user can invoke it again with the new
state. A newly bound keyboard on a focused owning client receives current enter,
pressed-key and modifier state.

The helper's native host connection is lazy and has no `wl_surface`. It exists
only while private keyboard resources need the host keymap/repeat source. Native
seat loss or invalid host data withdraws keyboard readiness without disrupting
passive or pointer surfaces. Raw keyboard clients may use ordinary XKB text/compose.
Clients that need the host input method should use text-input-v3 as below.

## Damage and frame pacing

Prefer wl_surface.damage_buffer with accurate native-pixel damage for changed
content. The bridge can transmit a small committed rectangle into its existing
texture, while full upload remains the fallback for missing/large damage,
changed dimensions/format, cursor content and stalled output. Damage is consumed
on commit. Surface-coordinate damage remains supported through full uploads.
The demo compares complete deterministic chat redraws, so erased/changed text,
focus headings and non-Latin glyphs are all included in its damage bounds.

Use wl_surface.frame to pace animation rather than treating wl_buffer.release
as presentation. In the packaged bridge, requested callbacks follow actual Shell
paint of that view; they do not guarantee physical display presentation. A slow
consumer can legitimately reduce the number of client submissions for the same
external input stream. Images queued by clients that keep producing are bounded
and may supersede older unsent images. Surface state and lifecycle ordering is
preserved. An unchanged surface with no requested frame callback stays idle.

A null-buffer layer commit restores layer role creation defaults and clears its
configure/ack history. To remap the same role, set its desired layer properties,
commit without a buffer, wait for and acknowledge the fresh configure, then
attach again. wl_surface scale, viewport and input-region state are independent
of the reset; popup lifecycle remains separate.

## Host input methods and touch

Bind `zwp_text_input_manager_v3`, create a text input for the private seat, and
enable it after `enter`. Send surrounding text, content hints/purpose and the
cursor rectangle before `commit`. All v3 indices and deletion lengths are UTF-8
byte offsets at codepoint boundaries. The bridge converts them to host character
indices and places native candidates relative to the current overlay geometry.
Process preedit, deletion and committed text together on `done`; acknowledge
state with a new client commit. Host-consumed keys do not also generate raw
text. A raw-only client remains independent of the input method.

Use text_change_cause OTHER for external edits; this invalidates an in-progress
composition. The cause defaults to INPUT_METHOD after each commit. Focus loss,
disable, client/helper exit and a replacement enable end that session and discard
stale callbacks. At most 32 text resources, 4000 UTF-8 bytes of surrounding or
preedit text, and one host adapter per active focus are retained. The demo
`--chat --ime` uses Pango font fallback and reports exact `IME_COMMIT` strings.

A client may bind `wl_touch` without binding `wl_pointer` or accepting keyboard
focus. Contacts retain their original target until up/cancel, even after leaving
the input region. Cancellation ends all contacts for the owning client. A new
touch subscription invalidates queued old contacts; binding another resource
during a gesture cancels it so the new resource cannot receive orphan motion/up.
There are at most 64 touch resources and 32 concurrent contacts. The `--touch`
demo toggles once only for a completed tap that ends inside its control.
