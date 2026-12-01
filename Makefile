CC ?= cc
PKG_CONFIG ?= pkg-config
WAYLAND_SCANNER ?= wayland-scanner
CFLAGS ?= -O2 -g
CFLAGS += -std=c11 -Wall -Wextra -Werror -Wno-unused-parameter
CPPFLAGS += -Ibuild $(shell $(PKG_CONFIG) --cflags wayland-server pixman-1 glib-2.0)
LDLIBS += $(shell $(PKG_CONFIG) --libs wayland-server wayland-client pixman-1 xkbcommon glib-2.0)
UUID = layer-shell-bridge@local
CARGO ?= cargo
RUST_MANIFEST = examples/rust-demo/Cargo.toml
RUST_TARGET_DIR = $(CURDIR)/build/rust-demo-target
RUST_OVERLAY = $(RUST_TARGET_DIR)/debug/rust-demo-overlay
RUST_CONTROLLER = $(RUST_TARGET_DIR)/debug/rust-demo
RUST_QA = BRIDGE_QA_OVERLAY="$(RUST_OVERLAY)" BRIDGE_QA_CONTROLLER="$(RUST_CONTROLLER)" BRIDGE_QA_CONTROLLER_TITLE="Layer-shell bridge Rust demo"
LICENSE_FILES = LICENSE COPYING.NOTICE THIRD_PARTY_NOTICES
XML = protocols/wlr-layer-shell-unstable-v1.xml

.PHONY: all demo stage package check check-demo check-gnome check-chat check-p7 clean
SCALE_CODE = build/fractional-scale-v1-protocol.c build/viewporter-protocol.c
SCALE_SERVER = build/fractional-scale-v1-server.h build/viewporter-server.h
SCALE_CLIENT = build/fractional-scale-v1-client.h build/viewporter-client.h
all: build/bridge-helper
build/%-server.h: protocols/%.xml | build
	$(WAYLAND_SCANNER) server-header $< $@
build/%-client.h: protocols/%.xml | build
	$(WAYLAND_SCANNER) client-header $< $@
build/%-protocol.c: protocols/%.xml | build
	$(WAYLAND_SCANNER) private-code $< $@
build:
	mkdir -p $@
build/layer-shell-server.h: $(XML) | build
	$(WAYLAND_SCANNER) server-header $< $@
build/layer-shell-client.h: $(XML) | build
	$(WAYLAND_SCANNER) client-header $< $@
build/layer-shell-protocol.c: $(XML) | build
	$(WAYLAND_SCANNER) private-code $< $@
build/xdg-shell-protocol.c: protocols/xdg-shell.xml | build
	$(WAYLAND_SCANNER) private-code $< $@
build/bridge-helper: src/bridge-helper.c src/bridge-input.c src/bridge-input.h src/bridge-keyboard.c src/bridge-touch.c src/bridge-text.c build/text-input-unstable-v3-server.h build/text-input-unstable-v3-protocol.c src/bridge-private.h src/bridge-protocol.h src/bridge-render.c src/bridge-popup.c src/bridge-popup.h src/bridge-positioner.c src/bridge-positioner.h src/host-keymap.c src/host-keymap.h src/bridge-output.c src/bridge-viewport.c $(SCALE_SERVER) $(SCALE_CODE) build/xdg-shell-server.h build/layer-shell-server.h build/layer-shell-protocol.c build/xdg-shell-protocol.c
	$(CC) $(CPPFLAGS) $(CFLAGS) src/bridge-helper.c src/bridge-positioner.c src/host-keymap.c build/text-input-unstable-v3-protocol.c build/layer-shell-protocol.c build/xdg-shell-protocol.c $(SCALE_CODE) $(LDLIBS) -o $@
build/demo-overlay: src/demo-overlay.c src/demo-pointer.h src/demo-popup.h src/demo-popup.c src/demo-chat.h src/demo-touch.h build/text-input-unstable-v3-client.h build/text-input-unstable-v3-protocol.c $(SCALE_CLIENT) $(SCALE_CODE) build/xdg-shell-client.h build/layer-shell-client.h build/layer-shell-protocol.c build/xdg-shell-protocol.c
	$(CC) -Ibuild $(CFLAGS) $(shell $(PKG_CONFIG) --cflags wayland-client cairo xkbcommon pangocairo) src/demo-overlay.c build/text-input-unstable-v3-protocol.c build/layer-shell-protocol.c build/xdg-shell-protocol.c $(SCALE_CODE) $(shell $(PKG_CONFIG) --libs wayland-client cairo xkbcommon pangocairo) -o $@
demo: build/demo-overlay
	python3 scripts/demo.py
stage: all $(LICENSE_FILES)
	mkdir -p build/stage/$(UUID)/schemas
	cp extension/*.js extension/metadata.json build/stage/$(UUID)/
	cp extension/schemas/*.xml build/stage/$(UUID)/schemas/
	glib-compile-schemas --strict build/stage/$(UUID)/schemas
	cp build/bridge-helper $(LICENSE_FILES) build/stage/$(UUID)/
package: stage
	rm -f build/$(UUID).zip
	cd build/stage/$(UUID) && zip -r ../../$(UUID).zip extension.js input.js keyboard.js text.js utf8.js touch.js writer.js protocol.js paint.js presentation.js prefs.js displayName.js metadata.json bridge-helper schemas $(LICENSE_FILES)
check: all
	build/bridge-helper --help
	python3 -m py_compile scripts/demo.py scripts/capture-frames.py tests/headless/check.py tests/headless/underlay.py
	python3 tests/check-socket.py
	python3 tests/check-input.py
	python3 tests/check-outputs.py
	python3 tests/check-popups.py
	python3 tests/check-render.py
	gjs -m tests/check-paint.js
	gjs -m tests/check-presentation.js
	gjs -m tests/check-writer.js
	gjs -m tests/check-utf8.js
	GI_TYPELIB_PATH=/usr/lib64/mutter-51 LD_LIBRARY_PATH=/usr/lib64/mutter-51 gjs -m tests/check-touch.js
	python3 tests/check-text-touch.py
check-demo: build/demo-overlay
	build/demo-overlay --help
	python3 -m py_compile scripts/demo.py
check-gnome: package build/demo-overlay
	python3 tests/headless/check.py
	python3 tests/headless/check_outputs.py
check-chat: package build/demo-overlay
	python3 tests/headless/check_chat.py
check-p7: package build/demo-overlay
	python3 tests/headless/check_p7.py
clean:
	rm -rf build

.PHONY: check-perf
check-perf:
	python3 tests/perf/check.py

# Native Rust controller + separate protocol renderer; the C/Python demo stays available.
.PHONY: rust-demo build-rust-demo check-rust-demo check-rust-gnome
build-rust-demo:
	$(CARGO) build --locked --manifest-path $(RUST_MANIFEST) --target-dir "$(RUST_TARGET_DIR)" --bins
rust-demo: build-rust-demo
	"$(RUST_CONTROLLER)"
check-rust-demo: build-rust-demo
	$(CARGO) test --locked --manifest-path $(RUST_MANIFEST) --target-dir "$(RUST_TARGET_DIR)" --lib
	"$(RUST_OVERLAY)" --help
check-rust-gnome: package build-rust-demo
	$(RUST_QA) python3 tests/headless/check.py
	$(RUST_QA) python3 tests/headless/check_outputs.py
	$(RUST_QA) python3 tests/headless/check_chat.py
	$(RUST_QA) python3 tests/headless/check_p7.py
