# GNOME layer-shell bridge

Run shared-memory Wayland overlays above fullscreen applications on GNOME Shell 51. The extension hosts a small private layer-shell display; ordinary application windows stay on Mutter's desktop display. Passive overlays pass input through, clickable controls keep game keyboard focus, and a user shortcut can activate chat over a pointer-locked game.

While a mapped overlay image overlaps an active output, the bridge holds one
Mutter compositor unredirect inhibitor so a game's native scanout optimization
cannot bypass Shell-drawn overlays. It releases that reference when the final
image disappears, moves offscreen, or the helper/extension stops. This is event
driven and queues one repaint per transition. An idle bridge does not inhibit
scanout. GNOME 51 exposes this control for the whole compositor, so a visible
overlay can also affect scanout eligibility on other monitors.

Source: <https://github.com/ricperry/gnome-layer-shell-bridge>. Start with the native [Rust example](examples/rust-demo/README.md) or the [application integration guide](INTEGRATION.md). The original C renderer/Python controller remain available as reference clients. This project has not been integrated with or verified against Discord.

## Fresh checkout and prerequisites

The verified environment is Fedora 45 with GNOME Shell/Mutter 51.1. To build only the bridge and its local extension package, install these native build tools; Rust, wob and input-method test packages are optional:

```sh
sudo dnf install git gcc make pkgconf-pkg-config wayland-devel pixman-devel \
  glib2-devel libxkbcommon-devel zip

git clone https://github.com/ricperry/gnome-layer-shell-bridge.git
cd gnome-layer-shell-bridge
make package
```

`wayland-devel` supplies `wayland-scanner`; the vendored protocol XML is included. This produces `build/layer-shell-bridge@local.zip` with a helper built for the local architecture, complete license text and protocol notices. Continue with installation below; no demo or QA dependency is needed for this build.

## Install in a GNOME 51 session

```sh
gnome-extensions install build/layer-shell-bridge@local.zip
```

Log out of GNOME and log back in so Shell discovers the extension. Then enable it:

```sh
gnome-extensions enable layer-shell-bridge@local
```

For an upgrade, use `gnome-extensions install --force build/layer-shell-bridge@local.zip`, then log out and back in again. A local ZIP with its native helper is a manual-install evaluation package; it is not an extensions.gnome.org submission. That site's current review rules prohibit bundled native executables. [GNOME review guidelines](https://gjs.guide/extensions/review-guidelines/review-guidelines.html#scripts-and-binaries)

## Optional development and QA

For the native Rust example and the full C/Python/GUI evaluation suite, install the additional packages on Fedora 45:

```sh
sudo dnf install cairo-devel pango-devel gtk4-devel gjs mutter gnome-shell \
  libadwaita python3-gobject python3-cairo python3-pillow dbus-daemon \
  sdl2-compat-devel ibus ibus-anthy ibus-gtk4 binutils wob rust cargo
make check check-rust-demo
```

`mutter` supplies `gdctl` and the Clutter typelibs; `gnome-shell` supplies `gnome-extensions`. `make check` needs GJS and Mutter's GI libraries. Fedora 45's SDL2 pkg-config module is supplied by `sdl2-compat-devel`. GTK/Python/Cairo/Pillow support reference fixtures, SDL supports the locked-game fixture, and IBus/Anthy support the input-method test. A system `wob` on PATH is sufficient for passive tests; `WOB=/absolute/path/to/wob` overrides it. No ignored `build/reference/wob` is required.

The Rust example requires Rust 1.86 or newer (tested with rustc 1.97.1). Cargo uses the committed lockfile and may download registry dependencies on its first build. `make check-rust-demo` builds/tests both native Rust binaries without opening a window. These optional packages are not prerequisites for installing the bridge itself.

## GTK demo

Launch the native Rust GTK controller on the desktop display:

```sh
make rust-demo
# Or, after building:
build/rust-demo-target/debug/rust-demo
```

Keep the desktop's `WAYLAND_DISPLAY` unchanged. The controller starts the sibling Rust protocol renderer on the selected **Overlay Wayland display**, initially `layer-shell-bridge-0`. It does not invoke the C renderer or Python controller. Build both binaries together with `make build-rust-demo`; keep them beside one another when copying them.

- **Show test message** displays `Test message #1`, `#2`, and so on for three seconds. Only this action advances the counter.
- **Show mute button** opens a local demo mute control with a custom cursor; it does not change system audio. Right-click for a layer-parented Mute/Unmute menu. An outside dismissal click is consumed; subsequent input reaches the game.
- **Show chat** provides host-XKB text entry. **Chat with input method** uses native preedit, candidate UI and commit text.
- **Show touch control** creates an independent touch-only mute control. **Dismiss overlay** closes the active renderer.

The output selector follows the focused fullscreen application by default, with primary-monitor fallback. **Refresh outputs** lists stable connector names. An explicit choice remains on that connector. Moving the fullscreen window changes placement and buffer scale without disconnecting; layout, scale or primary changes restart the helper, requiring clients to reconnect.

Rust settings save to `$XDG_CONFIG_HOME/gnome-layer-shell-bridge/rust-demo.json` (normally `~/.config/gnome-layer-shell-bridge/rust-demo.json`). The controller reports missing/unresponsive displays and unavailable selected outputs while keeping its native window usable. Correct the setting and retry. Closing the controller stops its renderer. See [Rust CLI and implementation](examples/rust-demo/README.md).

## Keyboard chat

Switch to the fullscreen application and press **Super+F10**. The newest eligible on-demand chat on that output receives input, including over a locked pointer. Escape or Super+F10 returns to the application; with an active input-method conversion, Escape first cancels conversion. Selecting another native window preserves that selection. Crashes, helper exit, monitor restart and disable release owned focus and held keys. Pointer-only controls do not take keyboard focus.

The helper lazily opens a keyboard-only native connection, with no surface or focus request, to forward Mutter's actual XKB map and repeat settings. It closes that connection when the last private keyboard disappears. Ambiguous external multi-layout names defer activation instead of guessing. The shortcut exists only while an eligible on-demand client exists. Configure it with:

```sh
gsettings --schemadir build/stage/layer-shell-bridge@local/schemas set \
  org.gnome.shell.extensions.layer-shell-bridge toggle-chat "['<Super>F10']"
```

## Set the overlay display

```sh
gnome-extensions prefs layer-shell-bridge@local
```

Change **Overlay Wayland display** and choose **Save**. Turn the extension off and back on, then reconnect clients using the saved name. Saving does not restart a running helper. Monitor changes use the name selected at enable time.

Use a socket basename with no slashes/control characters; its full path under `$XDG_RUNTIME_DIR` must fit in 107 bytes. Spaces and Unicode are allowed. The helper refuses to replace existing sockets, files, symlinks or locks. Preferences flag names already in use, including the bridge's current name. Verify that no process owns stale crash files before removing those specific files. A legacy `LAYER_SHELL_BRIDGE_SOCKET` override applies only until a display preference is explicitly saved.

## Isolated functional verification

These targets create private HOME, D-Bus, Wayland and GNOME profiles with virtual monitors; they do not attach to the personal desktop. Run them serially:

```sh
make check-rust-gnome
# Original C/Python clients, retained independently:
make check-gnome check-chat check-p7
# Offline performance-accounting tests:
make check-perf
```

The packaged suites check exact wob pixels/pass-through, committed input regions, cursor/scroll/drag ownership, popup lifecycle, mixed 100/125/150% outputs and native glyphs, on-demand chat over a locked SDL Wayland game, host layouts/repeat, real Anthy and independent virtual touch. Screenshots/logs are saved under the printed `build/*-verification-*` directories. Virtual devices do not establish physical touchscreen acceptance.

The chat suite also checks presentation ownership before any screenshot or chat shortcut. A physical-monitor check confirmed passive chat visible over Cyberpunk 2077's main menu. The game reported windowed borderless mode at 3840×2160 with HDR10 PQ. Hardware direct-scanout state was not measured.

Rust functional coverage: nine unit tests and all four packaged private GNOME suites passed with the final Rust controller/renderer pair. The mixed-output suite compares the original native reference glyphs exactly at 100%, 125% and 150%; a separate raw-pixel comparison matches notification counters 1 and 20, mute and touch at 150%. Real Anthy, independent virtual touch, popup ownership and locked-game chat use the same fixtures as the references. These are functional results, not new CPU/GPU/wakeup measurements.

The [verification record](VERIFICATION.md) preserves the original C/Python/wob performance experiments, frozen ceilings, historical failures and scope. Rust functional checks are separate; no Rust performance parity is claimed. [Performance reproduction](tests/perf/README.md) includes source-only fallback budgets and per-repeat data; full historical raw diagnostics and frozen ZIPs remain local ignored artifacts.

## C/Python reference demo

```sh
make demo
# Build/check without opening a GUI:
make check-demo
# Standalone C renderer:
env -u WAYLAND_SOCKET build/demo-overlay --display layer-shell-bridge-0 --mute
```

The Python GTK controller uses `gnome-layer-shell-bridge/demo.json`; its settings are separate from the Rust example. Its passive, mute, popup, chat, IME, touch and output-selection behavior remains available for the original fixtures. Unmodified system wob can also connect directly:

```sh
WAYLAND_DISPLAY=layer-shell-bridge-0 wob -c tests/headless/wob.ini
```

Type `65` and press Enter, then `25` to redraw. The supplied configuration times out after ten seconds; Ctrl+C exits. Disable with `gnome-extensions disable layer-shell-bridge@local`.

## Scope

- The private display implements overlay layer surfaces, independent pointer/keyboard/touch resources, on-demand keyboard activation, text-input-v3 and layer-parented/nested xdg-shell v3 menus. Ordinary xdg toplevels, other layers and reserved panel space are unsupported.
- Rendering uses ARGB8888/XRGB8888 shared-memory buffers, CPU copies and texture uploads, bounded damage patches, frame superseding and paint-paced callbacks. Integer scale, fractional-scale-v1 and viewporter cropping/destinations are supported. Images are limited to 4096 pixels per dimension and 16 MiB each. DMA-BUF import is unsupported.
- GNOME 51 is the supported version. Topology/primary/scale changes restart the private display; clients reconnect. Private-session acceptance on the documented Fedora/AMD machine is not arbitrary hardware, compositor, game or client acceptance. Discord integration requires testing its actual client and distribution environment.

For passive inspection, [scripts/capture-frames.py](scripts/capture-frames.py) reads the helper's legacy LSB1 stream. The interactive private-pipe records are documented in [TRANSPORT.md](TRANSPORT.md); app-facing Wayland handshakes are in [INTEGRATION.md](INTEGRATION.md).

## License

Original project code, examples, tests and documentation are licensed under **GPL-3.0-or-later**; see [COPYING.NOTICE](COPYING.NOTICE) for the explicit grant and [LICENSE](LICENSE) for the complete text. Vendored protocol XML retains its upstream terms: [inventory](protocols/README.md) and [THIRD_PARTY_NOTICES](THIRD_PARTY_NOTICES). Cargo dependencies and system libraries retain their own licenses.
