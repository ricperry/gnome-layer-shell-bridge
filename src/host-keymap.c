#define _POSIX_C_SOURCE 200809L
#include "host-keymap.h"
#include <wayland-client.h>
#include <errno.h>
#include <stdbool.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

/* A keyboard-only native connection, created on first private get_keyboard.
 * It never creates a surface or takes desktop focus. */
struct host_keymap {
  struct wl_display *display;
  struct wl_registry *registry;
  struct wl_seat *seat;
  struct wl_keyboard *keyboard;
  host_keymap_changed changed;
  void *data;
  int fd;
  uint32_t size;
  int32_t rate, delay;
  bool repeat;
  bool failed;
  uint32_t seat_id;
};
static void publish(struct host_keymap *h) {
  if (h->fd >= 0 && h->repeat) h->changed(h->data, h->fd, h->size, h->rate, h->delay);
}
static void keymap(void *data, struct wl_keyboard *k, uint32_t format, int fd, uint32_t size) {
  struct host_keymap *h = data;
  struct stat st;
  if (format != WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1 || size < 2 || size > 4 * 1024 * 1024 ||
      fstat(fd, &st) < 0 || st.st_size < size) { close(fd); h->failed = true; return; }
  if (h->fd >= 0) close(h->fd);
  h->fd = fd; h->size = size; publish(h);
}
static void enter(void *d, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s, struct wl_array *keys) {}
static void leave(void *d, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s) {}
static void key(void *d, struct wl_keyboard *k, uint32_t serial, uint32_t t, uint32_t code, uint32_t state) {}
static void modifiers(void *d, struct wl_keyboard *k, uint32_t serial, uint32_t a, uint32_t b, uint32_t c, uint32_t group) {}
static void repeat(void *data, struct wl_keyboard *k, int32_t rate, int32_t delay) {
  struct host_keymap *h = data;
  if (rate < 0 || rate > 1000 || delay < 0 || delay > 60000) return;
  h->rate = rate; h->delay = delay; h->repeat = true; publish(h);
}
static const struct wl_keyboard_listener keyboard_listener = {keymap, enter, leave, key, modifiers, repeat};
static void capabilities(void *data, struct wl_seat *seat, uint32_t caps) {
  struct host_keymap *h = data;
  if ((caps & WL_SEAT_CAPABILITY_KEYBOARD) && !h->keyboard) {
    h->keyboard = wl_seat_get_keyboard(seat);
    wl_keyboard_add_listener(h->keyboard, &keyboard_listener, h);
  }
  else if (!(caps & WL_SEAT_CAPABILITY_KEYBOARD) && h->keyboard) h->failed = true;
}
static void seat_name(void *d, struct wl_seat *s, const char *n) {}
static const struct wl_seat_listener seat_listener = {capabilities, seat_name};
static void global(void *data, struct wl_registry *r, uint32_t name, const char *interface, uint32_t version) {
  struct host_keymap *h = data;
  if (!strcmp(interface, "wl_seat") && version >= 4 && !h->seat) {
    h->seat = wl_registry_bind(r, name, &wl_seat_interface, version < 5 ? version : 5);
    h->seat_id = name;
    wl_seat_add_listener(h->seat, &seat_listener, h);
  }
}
static void removed(void *d, struct wl_registry *r, uint32_t n) {
  struct host_keymap *h = d; if (n == h->seat_id) h->failed = true;
}
static const struct wl_registry_listener registry_listener = {global, removed};
struct host_keymap *host_keymap_open(const char *name, host_keymap_changed changed, void *data) {
  if (!name || !*name) return NULL;
  struct host_keymap *h = calloc(1, sizeof *h);
  if (!h) return NULL;
  h->fd = -1; h->changed = changed; h->data = data;
  h->display = wl_display_connect(name);
  if (!h->display) { free(h); return NULL; }
  h->registry = wl_display_get_registry(h->display);
  wl_registry_add_listener(h->registry, &registry_listener, h);
  wl_display_flush(h->display);
  return h;
}
int host_keymap_fd(struct host_keymap *h) { return wl_display_get_fd(h->display); }
int host_keymap_dispatch(struct host_keymap *h, int readable) {
  if (readable && wl_display_dispatch(h->display) < 0) return -1;
  if (wl_display_dispatch_pending(h->display) < 0) return -1;
  if (h->failed) return -1;
  if (wl_display_flush(h->display) < 0) return errno == EAGAIN ? 1 : -1;
  return 0;
}
void host_keymap_close(struct host_keymap *h) {
  if (!h) return;
  if (h->fd >= 0) close(h->fd);
  if (h->keyboard) wl_keyboard_release(h->keyboard);
  if (h->seat) {
    if (wl_seat_get_version(h->seat) >= 5) wl_seat_release(h->seat);
    else wl_seat_destroy(h->seat);
  }
  if (h->registry) wl_registry_destroy(h->registry);
  wl_display_flush(h->display);
  wl_display_disconnect(h->display);
  free(h);
}
