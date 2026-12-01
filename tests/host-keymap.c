#define _GNU_SOURCE
#include <wayland-server.h>
#include <xkbcommon/xkbcommon.h>
#include <sys/mman.h>
#include <unistd.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
static int mapfd; static size_t mapsize;
static void destroy(struct wl_client *c, struct wl_resource *r) {wl_resource_destroy(r);}
static const struct wl_keyboard_interface keyboard_impl = {.release = destroy};
static void keyboard_gone(struct wl_resource *r) {puts("HOST_KEYBOARD_CLOSE"); fflush(stdout);}
static void get_keyboard(struct wl_client *c, struct wl_resource *seat, uint32_t id) {
  struct wl_resource *r = wl_resource_create(c, &wl_keyboard_interface, wl_resource_get_version(seat), id);
  wl_resource_set_implementation(r, &keyboard_impl, NULL, keyboard_gone);
  wl_keyboard_send_keymap(r, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, mapfd, mapsize);
  wl_keyboard_send_repeat_info(r, 25, 250); puts("HOST_KEYBOARD_OPEN"); fflush(stdout);
}
static void unsupported(struct wl_client *c, struct wl_resource *r, uint32_t id) {wl_resource_post_error(r, 0, "keyboard-only test source");}
static const struct wl_seat_interface seat_impl = {.get_pointer = unsupported, .get_keyboard = get_keyboard, .get_touch = unsupported, .release = destroy};
static void bind_seat(struct wl_client *c, void *data, uint32_t version, uint32_t id) {
  struct wl_resource *r = wl_resource_create(c, &wl_seat_interface, version, id);
  wl_resource_set_implementation(r, &seat_impl, NULL, NULL);
  wl_seat_send_capabilities(r, WL_SEAT_CAPABILITY_KEYBOARD); wl_seat_send_name(r, "host-fixture");
}
int main(void) {
  struct xkb_context *context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
  struct xkb_rule_names rules = {.layout = "us,de"};
  struct xkb_keymap *map = xkb_keymap_new_from_names(context, &rules, XKB_KEYMAP_COMPILE_NO_FLAGS);
  char *text = xkb_keymap_get_as_string(map, XKB_KEYMAP_FORMAT_TEXT_V1); mapsize = strlen(text) + 1;
  mapfd = memfd_create("fixture-keymap", MFD_CLOEXEC); ftruncate(mapfd, mapsize); write(mapfd, text, mapsize); free(text);
  struct wl_display *display = wl_display_create();
  wl_global_create(display, &wl_seat_interface, 5, NULL, bind_seat);
  if (wl_display_add_socket(display, "host-fixture") < 0) return 1;
  puts("HOST_READY"); fflush(stdout); wl_display_run(display); return 0;
}
