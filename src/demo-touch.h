struct demo_touch {
  bool enabled;
  struct wl_touch *touch;
  struct demo_pointer *owner;
  struct {bool active, inside;} contacts[32];
};
static bool touch_inside(wl_fixed_t x, wl_fixed_t y) {
  return wl_fixed_to_double(x) >= 16 && wl_fixed_to_double(x) < 184 && wl_fixed_to_double(y) >= 16 && wl_fixed_to_double(y) < 64;
}
static void demo_touch_down(void *data, struct wl_touch *t, uint32_t serial, uint32_t time, struct wl_surface *s, int32_t id, wl_fixed_t x, wl_fixed_t y) {
  struct demo_touch *d = data; if (id < 0 || id >= 32) return;
  d->contacts[id].active = true; d->contacts[id].inside = touch_inside(x, y);
  printf("TOUCH_DOWN %d %.2f %.2f\n", id, wl_fixed_to_double(x), wl_fixed_to_double(y)); fflush(stdout);
}
static void demo_touch_up(void *data, struct wl_touch *t, uint32_t serial, uint32_t time, int32_t id) {
  struct demo_touch *d = data; if (id < 0 || id >= 32) return;
  if (d->contacts[id].active && d->contacts[id].inside) {
    d->owner->muted = !d->owner->muted; d->owner->dirty = true;
    printf("MUTE %d\n", d->owner->muted);
  }
  d->contacts[id].active = false; printf("TOUCH_UP %d\n", id); fflush(stdout);
}
static void demo_touch_motion(void *data, struct wl_touch *t, uint32_t time, int32_t id, wl_fixed_t x, wl_fixed_t y) {
  struct demo_touch *d = data; if (id < 0 || id >= 32) return;
  d->contacts[id].inside = d->contacts[id].inside && touch_inside(x, y);
  printf("TOUCH_MOTION %d %.2f %.2f\n", id, wl_fixed_to_double(x), wl_fixed_to_double(y)); fflush(stdout);
}
static void demo_touch_frame(void *d, struct wl_touch *t) {}
static void demo_touch_cancel(void *data, struct wl_touch *t) {
  struct demo_touch *d = data; memset(d->contacts, 0, sizeof d->contacts); puts("TOUCH_CANCEL"); fflush(stdout);
}
static const struct wl_touch_listener demo_touch_listener = {.down = demo_touch_down, .up = demo_touch_up, .motion = demo_touch_motion,
  .frame = demo_touch_frame, .cancel = demo_touch_cancel};
static void demo_touch_capabilities(void *data, struct wl_seat *seat, uint32_t caps) {
  struct demo_touch *d = data;
  if ((caps & WL_SEAT_CAPABILITY_TOUCH) && !d->touch) {d->touch = wl_seat_get_touch(seat); wl_touch_add_listener(d->touch, &demo_touch_listener, d);}
}
static const struct wl_seat_listener demo_touch_seat_listener = {.capabilities = demo_touch_capabilities, .name = demo_seat_name};
