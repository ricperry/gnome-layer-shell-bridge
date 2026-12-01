/* Local mute-state and pointer menu demo; system audio is unchanged. */
#include "demo-popup.h"
struct demo_pointer {
  struct wl_seat *seat;
  struct wl_pointer *pointer;
  struct wl_surface *surface, *cursor;
  struct wl_buffer *buffer;
  cairo_surface_t *image;
  bool enabled, muted, pressed, dirty, busy;
  double x, y;
  struct wl_surface *entered;
  struct demo_menu menu;
};
static void demo_button_draw(cairo_surface_t *image, bool muted) {
  cairo_t *cr = cairo_create(image);
  cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE);
  cairo_set_source_rgba(cr, 0, 0, 0, 0);
  cairo_paint(cr);
  cairo_set_source_rgba(cr, muted ? .65 : .12, muted ? .22 : .38, .28, 1);
  cairo_rectangle(cr, 16, 16, 168, 48);
  cairo_fill(cr);
  cairo_set_source_rgb(cr, 1, 1, 1);
  cairo_select_font_face(cr, "sans-serif", CAIRO_FONT_SLANT_NORMAL, CAIRO_FONT_WEIGHT_BOLD);
  cairo_set_font_size(cr, 20);
  const char *text = muted ? "Unmute" : "Mute";
  cairo_text_extents_t extents;
  cairo_text_extents(cr, text, &extents);
  cairo_move_to(cr, 100 - extents.width / 2 - extents.x_bearing,
                 40 - extents.height / 2 - extents.y_bearing);
  cairo_show_text(cr, text);
  cairo_destroy(cr);
  cairo_surface_flush(image);
}
static void demo_button_update(struct demo_pointer *p) {
  if (!p->dirty || p->busy) return;
  demo_button_draw(p->image, p->muted);
  wl_surface_attach(p->surface, p->buffer, 0, 0);
  wl_surface_damage(p->surface, 0, 0, 200, 80);
  wl_surface_commit(p->surface);
  p->dirty = false;
  p->busy = true;
}
static void demo_buffer_release(void *data, struct wl_buffer *buffer) {
  ((struct demo_pointer *)data)->busy = false;
}
static const struct wl_buffer_listener demo_buffer_listener = {.release = demo_buffer_release};
static void demo_enter(void *data, struct wl_pointer *pointer, uint32_t serial,
                        struct wl_surface *surface, wl_fixed_t x, wl_fixed_t y) {
  struct demo_pointer *p = data;
  p->x = wl_fixed_to_double(x);
  p->y = wl_fixed_to_double(y);
  p->entered = surface;
  wl_pointer_set_cursor(pointer, serial, p->cursor, 2, 2);
  printf("ENTER %u %.2f %.2f\n", serial, p->x, p->y);
  fflush(stdout);
}
static void demo_leave(void *data, struct wl_pointer *pointer, uint32_t serial,
                        struct wl_surface *surface) {
  ((struct demo_pointer *)data)->pressed = false;
  puts("LEAVE");
  fflush(stdout);
}
static void demo_motion(void *data, struct wl_pointer *pointer, uint32_t time,
                         wl_fixed_t x, wl_fixed_t y) {
  struct demo_pointer *p = data;
  p->x = wl_fixed_to_double(x);
  p->y = wl_fixed_to_double(y);
}
static void demo_button(void *data, struct wl_pointer *pointer, uint32_t serial,
                         uint32_t time, uint32_t button, uint32_t state) {
  struct demo_pointer *p = data;
  printf("BUTTON %u %u %u\n", serial, button, state);
  if (button == 0x111 && state == WL_POINTER_BUTTON_STATE_PRESSED && p->entered == p->surface) {
    demo_menu_open(p, serial);
    fflush(stdout);
    return;
  }
  if (p->entered == p->menu.surface && p->menu.popup) {
    if (button == 0x110) {
      if (state == WL_POINTER_BUTTON_STATE_PRESSED)
        p->menu.pressed = true;
      else if (p->menu.pressed) {
        if (p->x >= 0 && p->x < p->menu.width && p->y >= 0 && p->y < p->menu.height / 2) {
          p->muted = !p->muted; p->dirty = true;
          printf("MUTE %d\n", p->muted);
        }
        demo_menu_close(p);
      }
    }
    fflush(stdout);
    return;
  }
  if (p->menu.popup) { fflush(stdout); return; }
  if (button == 0x110) {
    bool inside = p->x >= 16 && p->x < 184 && p->y >= 16 && p->y < 64;
    if (state == WL_POINTER_BUTTON_STATE_PRESSED)
      p->pressed = inside;
    else {
      if (p->pressed && inside) {
        p->muted = !p->muted;
        p->dirty = true;
        printf("MUTE %d\n", p->muted);
      }
      p->pressed = false;
    }
  }
  fflush(stdout);
}
static void demo_axis(void *data, struct wl_pointer *p, uint32_t time,
                       uint32_t axis, wl_fixed_t value) {
  printf("SCROLL %u %.2f\n", axis, wl_fixed_to_double(value));
  fflush(stdout);
}
static void demo_frame(void *data, struct wl_pointer *p) {}
static void demo_axis_source(void *data, struct wl_pointer *p, uint32_t source) {}
static void demo_axis_stop(void *data, struct wl_pointer *p, uint32_t time, uint32_t axis) {}
static void demo_axis_discrete(void *data, struct wl_pointer *p, uint32_t axis, int32_t discrete) {}
static const struct wl_pointer_listener demo_pointer_listener = {
    .enter = demo_enter, .leave = demo_leave, .motion = demo_motion,
    .button = demo_button, .axis = demo_axis, .frame = demo_frame,
    .axis_source = demo_axis_source, .axis_stop = demo_axis_stop,
    .axis_discrete = demo_axis_discrete};
static void demo_capabilities(void *data, struct wl_seat *seat, uint32_t capabilities) {
  struct demo_pointer *p = data;
  if ((capabilities & WL_SEAT_CAPABILITY_POINTER) && !p->pointer) {
    p->pointer = wl_seat_get_pointer(seat);
    wl_pointer_add_listener(p->pointer, &demo_pointer_listener, p);
  }
}
static void demo_seat_name(void *data, struct wl_seat *seat, const char *name) {}
static const struct wl_seat_listener demo_seat_listener = {
    .capabilities = demo_capabilities, .name = demo_seat_name};
