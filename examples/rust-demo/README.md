# Native Rust overlay example

This is a complete Rust pair: a GTK 4 desktop controller (`rust-demo`) and a separate Wayland protocol renderer (`rust-demo-overlay`). The controller is not a wrapper around Python, and the renderer does not call the C demo. [Cargo.toml](Cargo.toml) defines both binaries; Cargo.lock pins registry resolution. The original C/Python clients remain in the root checkout.

## Build and run

Use the [Fedora prerequisites](../../README.md#fresh-checkout-and-prerequisites), Rust ≥1.86 (tested with 1.97.1), and an enabled GNOME 51 bridge:

```sh
make build-rust-demo
make check-rust-demo
make rust-demo
```

Run Make from the repository root. Binaries are `build/rust-demo-target/debug/rust-demo` and `build/rust-demo-target/debug/rust-demo-overlay`; the controller locates its renderer beside itself. Cargo uses `--locked` and may download dependencies on the first build. The builds target the local CPU/architecture. A renderer-only build can omit GTK controller support:

```sh
cargo build --locked --manifest-path examples/rust-demo/Cargo.toml \
  --target-dir build/rust-demo-target --no-default-features --bin rust-demo-overlay
```

The controller remains on the normal desktop display. Its saved **Overlay Wayland display** and output selection affect only the renderer. Settings live in `$XDG_CONFIG_HOME/gnome-layer-shell-bridge/rust-demo.json`, separate from the Python reference controller's `demo.json`. Startup failures are shown in the controller; changing the display/output and retrying keeps the main window usable.

## Renderer CLI

```sh
build/rust-demo-target/debug/rust-demo-overlay --display layer-shell-bridge-0 --counter 1
build/rust-demo-target/debug/rust-demo-overlay --display layer-shell-bridge-0 --mute
build/rust-demo-target/debug/rust-demo-overlay --display layer-shell-bridge-0 --mute --edge bottom-right
build/rust-demo-target/debug/rust-demo-overlay --display layer-shell-bridge-0 --chat
build/rust-demo-target/debug/rust-demo-overlay --display layer-shell-bridge-0 --chat --ime
build/rust-demo-target/debug/rust-demo-overlay --display layer-shell-bridge-0 --touch
build/rust-demo-target/debug/rust-demo-overlay --display layer-shell-bridge-0 --list-outputs
```

Choose exactly one mode; `--ime` requires `--chat`, and `--edge` requires `--mute`. `--output CONNECTOR` selects an advertised connector; leaving it unset follows fullscreen. `--list-outputs` emits NUL-separated names. `--display` accepts a socket basename under XDG_RUNTIME_DIR or an absolute socket path. The renderer opens that Unix socket explicitly; it does not replace the controller's process-wide WAYLAND_DISPLAY or consume an inherited WAYLAND_SOCKET.

Messages disappear after three seconds. Mute is local demo state. Right-click opens a real constrained xdg popup; outside click dismisses it. Chat requires the user shortcut Super+F10. Raw chat uses the host XKB map/compose; `--ime` uses text-input-v3. Touch subscriptions are independent of pointer/keyboard capability.

## Code entry points

| Code | Purpose |
| --- | --- |
| `src/controller.rs` | Native GTK settings/output selector, asynchronous renderer lifecycle and status |
| `src/args.rs` | Explicit socket selection and validated CLI modes |
| `src/overlay/mod.rs`, `dispatch.rs` | Registry, layer surface, buffers, scale and input dispatch |
| `src/overlay/popup.rs` | Positioner/menu ownership and dismissal |
| `src/draw.rs` | Native Cairo/Pango drawing at the configured scale |
| `src/keyboard.rs`, `text.rs` | Host XKB/repeat and UTF-8 text-input state |

## Verification and limits

`make check-rust-gnome` runs the same packaged private GNOME suites with the Rust binaries selected. The default `make check-gnome/check-chat/check-p7` paths remain the C/Python references. Selectors are BRIDGE_QA_OVERLAY (one executable path), BRIDGE_QA_CONTROLLER (one executable path) and BRIDGE_QA_CONTROLLER_TITLE (expected native window title); commands use argv, not a shell.

nine unit tests and all four packaged private GNOME suites passed with the final Rust controller/renderer pair. The mixed-output suite compares the original native reference glyphs exactly at 100%, 125% and 150%; a separate raw-pixel comparison matches notification counters 1 and 20, mute and touch at 150%. Real Anthy, independent virtual touch, popup ownership and locked-game chat use the same fixtures as the references. These are functional results, not new CPU/GPU/wakeup measurements.

The historical frozen CPU/GPU/wakeup budgets were measured with the C/Python/wob fixtures, not this Rust pair. This example uses shared-memory CPU rendering; it is not a GPU import path, a shipping Discord implementation or acceptance for physical touch hardware. See [integration and shipping QA](../../INTEGRATION.md) and [retained verification](../../VERIFICATION.md).

This example is **GPL-3.0-or-later**, like the original project implementation; copying/adapting its code carries those terms. An independently written protocol client can use the upstream Wayland interfaces without copying the demo implementation. Protocol XML and Cargo dependencies retain their respective upstream licenses; see [COPYING.NOTICE](../../COPYING.NOTICE) and the root third-party inventory.
