# Vendored protocol definitions

These six authoritative XML files are kept unchanged. Their complete upstream
notices remain in each file and are reproduced in the packaged
[THIRD_PARTY_NOTICES](../THIRD_PARTY_NOTICES). The original bridge implementation
uses GPL-3.0-or-later; the vendored files retain their respective upstream terms.

The five wayland-protocols Git blob IDs were checked against the upstream
mirror API. Layer-shell was compared byte-for-byte with the published
wayland-protocols-wlr 0.3.12 crate. A blob ID identifies these exact bytes; the
main-branch links below are navigation aids, not a claim about a pinned commit.

| Vendored file | Upstream path | Provenance check | SHA-256 |
| --- | --- | --- | --- |
| `fractional-scale-v1.xml` | [wayland-protocols: staging/fractional-scale/fractional-scale-v1.xml](https://github.com/wayland-mirror/wayland-protocols/blob/main/staging/fractional-scale/fractional-scale-v1.xml) | Git blob `350bfc01eafa03e0b8a9cebbb6c59c398201ba8c` (matched upstream mirror API) | `5941de5d28f427ecdadddc8623a6f6af0a30b0ab4726847236ba7a7652b81316` |
| `presentation-time.xml` | [wayland-protocols: stable/presentation-time/presentation-time.xml](https://github.com/wayland-mirror/wayland-protocols/blob/main/stable/presentation-time/presentation-time.xml) | Git blob `d1731f0369cf010ddf7cad69b2fbb418dbf5ccc7` (matched upstream mirror API) | `57c15a794125d5c3b3d83f5069a10d96d23988cb464ae9f3635b7116a10ab481` |
| `text-input-unstable-v3.xml` | [wayland-protocols: unstable/text-input/text-input-unstable-v3.xml](https://github.com/wayland-mirror/wayland-protocols/blob/main/unstable/text-input/text-input-unstable-v3.xml) | Git blob `1fae54d7ba7617a2e218835ec56f4813161df3af` (matched upstream mirror API) | `49048087a67011a8840bca889cd2b0ba374382be1ed54ec98adf7837fdca1982` |
| `viewporter.xml` | [wayland-protocols: stable/viewporter/viewporter.xml](https://github.com/wayland-mirror/wayland-protocols/blob/main/stable/viewporter/viewporter.xml) | Git blob `c732d8c35bc61f9425e65c94d260e6878b736fd0` (matched upstream mirror API) | `d5da5c61107c53062c7a73093bd72676a0d643fa04eb1867411126600a75fc54` |
| `wlr-layer-shell-unstable-v1.xml` | [wayland-protocols-wlr 0.3.12 crate: wlr-protocols/unstable/wlr-layer-shell-unstable-v1.xml](https://crates.io/crates/wayland-protocols-wlr/0.3.12) | Byte-for-byte match with the published crate file | `87e0b9c837aecd6977f76f3c47d73088b7159871f5d979dc1840f6cadb5e2ed8` |
| `xdg-shell.xml` | [wayland-protocols: stable/xdg-shell/xdg-shell.xml](https://github.com/wayland-mirror/wayland-protocols/blob/main/stable/xdg-shell/xdg-shell.xml) | Git blob `f8b78eea7bf3bd686753befd30e83f757326aed0` (matched upstream mirror API) | `7ba7f9c8473deee674cb1f154a18abd0bb0cc072604fc055b0c15e459fc4c7df` |

The XML may define newer interfaces than this server exposes. The advertised
versions and supported subset are documented in [INTEGRATION.md](../INTEGRATION.md).
Do not replace these snapshots merely to update a link. Re-run protocol and
packaged checks when intentionally changing a definition.
