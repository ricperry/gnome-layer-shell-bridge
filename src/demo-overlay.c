#define _GNU_SOURCE
#include "layer-shell-client.h"
#include "fractional-scale-v1-client.h"
#include "viewporter-client.h"
#include "xdg-shell-client.h"
#include <cairo.h>
#include <errno.h>
#include <poll.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <time.h>
#include <unistd.h>
#include <wayland-client.h>
#include "demo-pointer.h"
#include "demo-popup.c"
#include "demo-chat.h"
#include "demo-touch.h"

/* A separate connection keeps the GTK window on the desktop's display. */
struct overlay {
  struct wl_compositor *compositor;
  struct wl_shm *shm;
  struct zwlr_layer_shell_v1 *shell;
  bool configured, closed;
  uint32_t width, height;
  struct demo_pointer input;
  struct demo_chat chat;
  struct demo_touch touch;
  struct wp_fractional_scale_manager_v1 *fractional_manager;
  struct wp_viewporter *viewporter;
  struct wp_viewport *viewport;
  struct wl_surface *surface;
  struct wl_output *outputs[16];
  char output_names[16][128];
  unsigned output_count, scale120;
  bool needs_render;
  int fd;
  void *pixels;
  size_t bytes;
  const char *number;
};

static void output_geometry(void *data, struct wl_output *output, int32_t x, int32_t y,
    int32_t pw, int32_t ph, int32_t subpixel, const char *make, const char *model, int32_t transform) {}
static void output_mode(void *data, struct wl_output *output, uint32_t flags,
    int32_t width, int32_t height, int32_t refresh) {}
static void output_done(void *data, struct wl_output *output) {}
static void output_scale(void *data, struct wl_output *output, int32_t scale) {}
static void output_name(void *data, struct wl_output *output, const char *name) {
  struct overlay *o = data;
  for (unsigned i = 0; i < o->output_count; i++)
    if (o->outputs[i] == output) snprintf(o->output_names[i], sizeof o->output_names[i], "%s", name);
}
static void output_description(void *data, struct wl_output *output, const char *description) {}
static const struct wl_output_listener output_listener = {.geometry = output_geometry,
  .mode = output_mode, .done = output_done, .scale = output_scale,
  .name = output_name, .description = output_description};
static void preferred_scale(void *data, struct wp_fractional_scale_v1 *fractional, uint32_t scale) {
  struct overlay *o = data;
  if (scale >= 120 && scale <= 960 && o->scale120 != scale) {
    o->scale120 = scale;
    o->needs_render = true;
    o->input.menu.scale120 = scale;
  }
}
static const struct wp_fractional_scale_v1_listener fractional_listener = {.preferred_scale = preferred_scale};

static void global(void *data, struct wl_registry *registry, uint32_t name,
                   const char *interface, uint32_t version) {
  struct overlay *o = data;
  if (!strcmp(interface, "wl_compositor"))
    o->compositor = wl_registry_bind(registry, name, &wl_compositor_interface,
                                    version < 4 ? version : 4);
  else if (!strcmp(interface, "wl_shm"))
    o->shm = wl_registry_bind(registry, name, &wl_shm_interface, 1);
  else if (!strcmp(interface, "zwlr_layer_shell_v1"))
    o->shell = wl_registry_bind(registry, name, &zwlr_layer_shell_v1_interface,
                               version < 4 ? version : 4);
  else if (!strcmp(interface, "wp_fractional_scale_manager_v1"))
    o->fractional_manager = wl_registry_bind(registry, name, &wp_fractional_scale_manager_v1_interface, 1);
  else if (!strcmp(interface, "zwp_text_input_manager_v3") && o->chat.ime)
    o->chat.text_manager = wl_registry_bind(registry, name, &zwp_text_input_manager_v3_interface, 1);
  else if (!strcmp(interface, "wp_viewporter"))
    o->viewporter = wl_registry_bind(registry, name, &wp_viewporter_interface, 1);
  else if (!strcmp(interface, "xdg_wm_base") && o->input.enabled) {
    o->input.menu.wm = wl_registry_bind(registry, name, &xdg_wm_base_interface, version < 3 ? version : 3);
    xdg_wm_base_add_listener(o->input.menu.wm, &demo_wm_listener, NULL);
  }
  else if (!strcmp(interface, "wl_output") && o->output_count < 16) {
    struct wl_output *output = wl_registry_bind(registry, name, &wl_output_interface, version < 4 ? version : 4);
    o->outputs[o->output_count++] = output;
    wl_output_add_listener(output, &output_listener, o);
  }
  else if (!strcmp(interface, "wl_seat") && (o->input.enabled || o->chat.enabled || o->touch.enabled)) {
    o->input.seat = wl_registry_bind(registry, name, &wl_seat_interface,
                                      version < 5 ? version : 5);
    wl_seat_add_listener(o->input.seat, o->chat.enabled ? &chat_seat_listener : o->touch.enabled ? &demo_touch_seat_listener : &demo_seat_listener, o->chat.enabled ? (void *)&o->chat : o->touch.enabled ? (void *)&o->touch : (void *)&o->input);
  }
}
static void global_remove(void *data, struct wl_registry *registry,
                          uint32_t name) {}
static const struct wl_registry_listener registry_listener = {
    .global = global, .global_remove = global_remove};

static void configure(void *data, struct zwlr_layer_surface_v1 *layer,
                      uint32_t serial, uint32_t width, uint32_t height) {
  struct overlay *o = data;
  zwlr_layer_surface_v1_ack_configure(layer, serial);
  o->width = width ? width : 420;
  o->height = height ? height : 112;
  o->configured = true;
  o->needs_render = true;
}
static void closed(void *data, struct zwlr_layer_surface_v1 *layer) {
  ((struct overlay *)data)->closed = true;
}
static const struct zwlr_layer_surface_v1_listener layer_listener = {
    .configure = configure, .closed = closed};

static int64_t milliseconds(void) {
  struct timespec now;
  clock_gettime(CLOCK_MONOTONIC, &now);
  return (int64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
}

static void draw(cairo_surface_t *image, const char *number, int w, int h) {
  cairo_t *cr = cairo_create(image);
  cairo_set_source_rgba(cr, .08, .10, .15, .96);
  cairo_paint(cr);
  cairo_set_source_rgb(cr, .45, .72, 1);
  cairo_rectangle(cr, 0, 0, 5, h);
  cairo_fill(cr);
  cairo_select_font_face(cr, "sans-serif", CAIRO_FONT_SLANT_NORMAL,
                         CAIRO_FONT_WEIGHT_BOLD);
  cairo_set_font_size(cr, 25);
  char text[80];
  snprintf(text, sizeof text, "Test message #%s", number);
  cairo_text_extents_t extents;
  cairo_text_extents(cr, text, &extents);
  if (extents.width > w - 48)
    cairo_set_font_size(cr, 25 * (w - 48) / extents.width);
  cairo_set_source_rgb(cr, 1, 1, 1);
  cairo_text_extents(cr, text, &extents);
  cairo_move_to(cr, (w - extents.width) / 2 - extents.x_bearing,
                 (h - extents.height) / 2 - extents.y_bearing);
  cairo_show_text(cr, text);
  cairo_destroy(cr);
  cairo_surface_flush(image);
}

/* Compare deterministic chat redraws so focus/header changes and erased text
 * are included automatically, without assuming Latin glyph extents. */
static bool changed_pixels(const uint8_t *previous, const uint8_t *pixels,
                            int width, int height, int stride, int box[4]) {
  int left = width, top = height, right = 0, bottom = 0;
  for (int y = 0; y < height; y++) {
    const uint32_t *old = (const uint32_t *)(previous + (size_t)y * stride);
    const uint32_t *now = (const uint32_t *)(pixels + (size_t)y * stride);
    if (!memcmp(old, now, (size_t)width * 4)) continue;
    for (int x = 0; x < width; x++) if (old[x] != now[x]) {
      if (x < left) left = x;
      if (x >= right) right = x + 1;
      if (y < top) top = y;
      if (y >= bottom) bottom = y + 1;
    }
  }
  box[0] = left; box[1] = top; box[2] = right - left; box[3] = bottom - top;
  return right > left && bottom > top;
}

static bool render_overlay(struct overlay *o) {
  if (!o->needs_render || o->input.busy) return true;
  int pw = ((uint64_t)o->width * o->scale120 + 60) / 120;
  int ph = ((uint64_t)o->height * o->scale120 + 60) / 120;
  if (pw < 1 || ph < 1 || pw > 4096 || ph > 4096 || (uint64_t)pw * ph * 4 > 16 * 1024 * 1024) return false;
  uint8_t *previous = NULL;
  if (o->chat.enabled && o->input.image && cairo_image_surface_get_width(o->input.image) == pw &&
      cairo_image_surface_get_height(o->input.image) == ph && o->pixels != MAP_FAILED) {
    previous = malloc(o->bytes);
    if (previous) memcpy(previous, o->pixels, o->bytes);
  }
  if (o->input.buffer) wl_buffer_destroy(o->input.buffer);
  if (o->input.image) cairo_surface_destroy(o->input.image);
  if (o->pixels != MAP_FAILED) munmap(o->pixels, o->bytes);
  if (o->fd >= 0) close(o->fd);
  o->fd = -1; o->pixels = MAP_FAILED; o->input.buffer = NULL; o->input.image = NULL;
  int stride = cairo_format_stride_for_width(CAIRO_FORMAT_ARGB32, pw);
  o->bytes = (size_t)stride * ph;
  o->fd = memfd_create("bridge-demo", MFD_CLOEXEC);
  if (o->fd < 0 || ftruncate(o->fd, o->bytes) < 0 ||
      (o->pixels = mmap(NULL, o->bytes, PROT_READ | PROT_WRITE, MAP_SHARED, o->fd, 0)) == MAP_FAILED) { free(previous); return false; }
  o->input.image = cairo_image_surface_create_for_data(o->pixels, CAIRO_FORMAT_ARGB32, pw, ph, stride);
  if (cairo_surface_status(o->input.image) != CAIRO_STATUS_SUCCESS) { free(previous); return false; }
  cairo_surface_set_device_scale(o->input.image, (double)pw / o->width, (double)ph / o->height);
  if (o->chat.enabled) { chat_draw(o->input.image, &o->chat, o->width, o->height); o->chat.dirty = false; }
  else if (o->input.enabled || o->touch.enabled) demo_button_draw(o->input.image, o->input.muted);
  else draw(o->input.image, o->number, o->width, o->height);
  struct wl_shm_pool *pool = wl_shm_create_pool(o->shm, o->fd, o->bytes);
  o->input.buffer = wl_shm_pool_create_buffer(pool, 0, pw, ph, stride, WL_SHM_FORMAT_ARGB8888);
  wl_shm_pool_destroy(pool);
  wl_buffer_add_listener(o->input.buffer, &demo_buffer_listener, &o->input);
  if (o->viewport) wp_viewport_set_destination(o->viewport, o->width, o->height);
  wl_surface_attach(o->surface, o->input.buffer, 0, 0);
  int box[4];
  if (!previous) wl_surface_damage_buffer(o->surface, 0, 0, pw, ph);
  else if (changed_pixels(previous, o->pixels, pw, ph, stride, box))
    wl_surface_damage_buffer(o->surface, box[0], box[1], box[2], box[3]);
  free(previous);
  wl_surface_commit(o->surface);
  o->input.busy = true; o->input.dirty = false; o->needs_render = false;
  if (getenv("BRIDGE_DEMO_REPORT_FRAMES"))
    fprintf(stderr, "FRAME logical=%ux%u native=%dx%d scale120=%u\n", o->width, o->height, pw, ph, o->scale120);
  return true;
}
static bool create_cursor(struct overlay *o) {
  int fd = memfd_create("bridge-cursor", MFD_CLOEXEC);
  if (fd < 0 || ftruncate(fd, 1024) < 0) { if (fd >= 0) close(fd); return false; }
  uint32_t *pixels = mmap(NULL, 1024, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  if (pixels == MAP_FAILED) { close(fd); return false; }
  for (int y = 0; y < 16; y++) for (int x = 0; x < 16; x++)
    pixels[y * 16 + x] = x >= 2 && y >= 2 && x <= y && x < 12 ? 0xffffffff : 0;
  struct wl_shm_pool *pool = wl_shm_create_pool(o->shm, fd, 1024);
  struct wl_buffer *buffer = wl_shm_pool_create_buffer(pool, 0, 16, 16, 64, WL_SHM_FORMAT_ARGB8888);
  wl_shm_pool_destroy(pool);
  o->input.cursor = wl_compositor_create_surface(o->compositor);
  wl_surface_attach(o->input.cursor, buffer, 0, 0);
  wl_surface_commit(o->input.cursor);
  munmap(pixels, 1024); close(fd);
  return true;
}

int main(int argc, char **argv) {
  const char *display_name = NULL, *output_name = NULL, *number = NULL, *edge = NULL;
  bool mute = false, chat = false, ime = false, touch = false, list = false;
  for (int i = 1; i < argc; i++) {
    if (!strcmp(argv[i], "--help")) {
      puts("demo-overlay --display NAME (--counter NUMBER | --mute | --chat [--ime] | --touch | --list-outputs) [--output CONNECTOR] [--edge top-left|top-right|bottom-left|bottom-right]"); return 0;
    }
    if (!strcmp(argv[i], "--ime")) { ime = true; continue; }
    if (!strcmp(argv[i], "--touch")) { touch = true; continue; }
    if (!strcmp(argv[i], "--chat")) { chat = true; continue; }
    if (!strcmp(argv[i], "--mute")) { mute = true; continue; }
    if (!strcmp(argv[i], "--list-outputs")) { list = true; continue; }
    if (i + 1 == argc) return 2;
    if (!strcmp(argv[i], "--display")) display_name = argv[++i];
    else if (!strcmp(argv[i], "--output")) output_name = argv[++i];
    else if (!strcmp(argv[i], "--counter")) number = argv[++i];
    else if (!strcmp(argv[i], "--edge")) edge = argv[++i];
    else return 2;
  }
  if (!display_name || !*display_name || (!mute && !chat && !touch && !list && !number) || ((int)mute + chat + touch > 1) || (ime && !chat) ||
      (number && (!*number || strlen(number) > 20 || strspn(number, "0123456789") != strlen(number)))) return 2;
  if (edge && (!mute || (strcmp(edge, "top-left") && strcmp(edge, "top-right") &&
      strcmp(edge, "bottom-left") && strcmp(edge, "bottom-right")))) return 2;
  unsetenv("WAYLAND_SOCKET");
  struct wl_display *display = wl_display_connect(display_name);
  if (!display) { fprintf(stderr, "Cannot connect to overlay display '%s': %s. Enable the bridge or check its name.\n", display_name, strerror(errno)); return 1; }
  int result = 1;
  struct overlay o = {.input.enabled = mute, .chat = {.enabled = chat, .ime = ime, .repeat_code = -1}, .touch.enabled = touch, .scale120 = 120, .fd = -1, .pixels = MAP_FAILED, .number = number};
  o.touch.owner = &o.input;
  if (chat) {
    setlocale(LC_CTYPE, ""); o.chat.context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    if (!o.chat.context) goto out;
    o.chat.table = xkb_compose_table_new_from_locale(o.chat.context, setlocale(LC_CTYPE, NULL), XKB_COMPOSE_COMPILE_NO_FLAGS);
    if (o.chat.table) o.chat.compose = xkb_compose_state_new(o.chat.table, XKB_COMPOSE_STATE_NO_FLAGS);
  }
  struct wl_registry *registry = wl_display_get_registry(display);
  wl_registry_add_listener(registry, &registry_listener, &o);
  if (wl_display_roundtrip(display) < 0 || wl_display_roundtrip(display) < 0) goto out;
  if (list) {
    for (unsigned i = 0; i < o.output_count; i++)
      if (*o.output_names[i]) { fputs(o.output_names[i], stdout); fputc(0, stdout); }
    result = 0; goto out;
  }
  if (!o.compositor || !o.shm || !o.shell || ((mute || chat || touch) && !o.input.seat) || (ime && !o.chat.text_manager)) {
    fprintf(stderr, "Display does not provide the requested layer-shell/shared-memory/pointer capabilities.\n"); goto out;
  }
  struct wl_output *selected = NULL;
  if (output_name) {
    for (unsigned i = 0; i < o.output_count; i++) if (!strcmp(output_name, o.output_names[i])) selected = o.outputs[i];
    if (!selected) { fprintf(stderr, "Output '%s' is unavailable. Reconnect or select another output.\n", output_name); goto out; }
  }
  o.surface = wl_compositor_create_surface(o.compositor);
  chat_ime_create(&o.chat, o.input.seat);
  o.input.surface = o.surface;
  if (o.fractional_manager && o.viewporter) {
    o.viewport = wp_viewporter_get_viewport(o.viewporter, o.surface);
    struct wp_fractional_scale_v1 *fractional = wp_fractional_scale_manager_v1_get_fractional_scale(o.fractional_manager, o.surface);
    wp_fractional_scale_v1_add_listener(fractional, &fractional_listener, &o);
  }
  struct wl_region *region = wl_compositor_create_region(o.compositor);
  if (mute || touch) wl_region_add(region, 16, 16, 168, 48);
  wl_surface_set_input_region(o.surface, region); wl_region_destroy(region);
  struct zwlr_layer_surface_v1 *layer = zwlr_layer_shell_v1_get_layer_surface(o.shell, o.surface, selected,
      ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY, "bridge-demo");
  o.input.menu.layer = layer; o.input.menu.compositor = o.compositor;
  o.input.menu.shm = o.shm; o.input.menu.viewporter = o.viewporter; o.input.menu.scale120 = o.scale120;
  zwlr_layer_surface_v1_add_listener(layer, &layer_listener, &o);
  zwlr_layer_surface_v1_set_size(layer, (mute || touch) ? 200 : 420, (mute || touch) ? 80 : 112);
  zwlr_layer_surface_v1_set_anchor(layer, (mute || touch) ? 0 : ZWLR_LAYER_SURFACE_V1_ANCHOR_TOP);
  if (edge && mute) {
    uint32_t anchor = strstr(edge, "top") ? 1 : 2;
    anchor |= strstr(edge, "left") ? 4 : 8;
    zwlr_layer_surface_v1_set_anchor(layer, anchor);
  }
  zwlr_layer_surface_v1_set_margin(layer, (mute || touch) ? 0 : 56, 0, 0, 0);
  zwlr_layer_surface_v1_set_exclusive_zone(layer, -1);
  zwlr_layer_surface_v1_set_keyboard_interactivity(layer, chat ? ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_ON_DEMAND : ZWLR_LAYER_SURFACE_V1_KEYBOARD_INTERACTIVITY_NONE);
  wl_surface_commit(o.surface);
  while (!o.configured && !o.closed) if (wl_display_dispatch(display) < 0) goto out;
  if (!o.configured || o.closed || (mute && !create_cursor(&o)) || !render_overlay(&o)) goto out;
  if (wl_display_roundtrip(display) < 0) goto out;
  puts(chat ? "CHAT_READY" : touch ? "TOUCH_READY" : "READY"); fflush(stdout);
  int64_t deadline = milliseconds() + ((mute || chat || touch) ? 600000 : 3000);
  while (!o.closed) {
    if (chat && o.chat.repeat_code >= 0 && milliseconds() >= o.chat.repeat_at) {
      chat_text(&o.chat, o.chat.repeat_code); o.chat.repeat_at = milliseconds() + 1000 / (o.chat.rate > 0 ? o.chat.rate : 1);
    }
    if (chat && o.chat.dirty) o.needs_render = true;
    if (!render_overlay(&o)) goto out;
    if (mute || touch) demo_button_update(&o.input);
    if (ime && o.chat.rect_dirty) chat_ime_state(&o.chat);
    if (wl_display_flush(display) < 0 && errno != EAGAIN) goto out;
    int64_t remaining = deadline - milliseconds();
    if (remaining <= 0) break;
    if (chat && o.chat.repeat_code >= 0) {
      int64_t repeat_wait = o.chat.repeat_at - milliseconds();
      if (repeat_wait < remaining) remaining = repeat_wait > 0 ? repeat_wait : 0;
    }
    struct pollfd pfd = {.fd = wl_display_get_fd(display), .events = POLLIN};
    int ready = poll(&pfd, 1, remaining);
    if (ready < 0 && errno == EINTR) continue;
    if (ready < 0 || (ready && wl_display_dispatch(display) < 0)) goto out;
  }
  result = 0;
out:
  demo_menu_close(&o.input);
  if (o.chat.layout) g_object_unref(o.chat.layout);
  if (o.chat.state) xkb_state_unref(o.chat.state);
  if (o.chat.keymap) xkb_keymap_unref(o.chat.keymap);
  if (o.chat.compose) xkb_compose_state_unref(o.chat.compose);
  if (o.chat.table) xkb_compose_table_unref(o.chat.table);
  if (o.chat.context) xkb_context_unref(o.chat.context);
  wl_display_disconnect(display);
  if (o.input.image) cairo_surface_destroy(o.input.image);
  if (o.pixels != MAP_FAILED) munmap(o.pixels, o.bytes);
  if (o.fd >= 0) close(o.fd);
  return result;
}
