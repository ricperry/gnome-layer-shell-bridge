/* Private protocol and pointer state. Included by bridge-helper.c only. */
#include <pixman.h>
#include <xkbcommon/xkbcommon.h>
#include "host-keymap.h"
struct server;
struct surface;
struct text_input;
struct touch {
  struct wl_resource *resource;
  struct server *server;
  struct wl_list link;
  uint32_t client_id;
};
struct pointer {
  struct wl_resource *resource;
  struct server *server;
  struct wl_list link;
  uint32_t enter_serial;
};
struct keyboard {
  struct wl_resource *resource;
  struct server *server;
  struct wl_list link;
};
struct input {
  bool enabled;
  struct wl_list surfaces, pointers;
  struct surface *focus, *grab, *cursor;
  uint32_t buttons[32];
  unsigned button_count;
  int hotspot_x, hotspot_y;
  wl_fixed_t focus_x, focus_y;
  uint8_t command[40];
  size_t command_length;
  uint8_t text_command[4112];
  size_t text_length, text_expected;
  struct wl_event_source *source;
  struct wl_list keyboards;
  struct surface *keyboard_focus;
  struct host_keymap *host;
  struct wl_event_source *host_source;
  const char *host_display;
  struct xkb_keymap *keymap;
  int keymap_fd;
  uint32_t keymap_size, keymap_generation;
  int32_t repeat_rate, repeat_delay;
  uint32_t keys[256];
  unsigned key_count;
  uint32_t modifiers[4];
  bool host_invalid;
  struct surface *menu_top;
  uint32_t menu_state[66];
  struct { struct surface *surface; uint32_t serial; uint64_t time; bool used; } presses[64];
  unsigned next_press;
  struct wl_list text_inputs;
  struct text_input *text_active;
  uint32_t next_text_id, text_epoch;
  struct wl_list touches;
  uint32_t next_touch_client;
  struct { struct surface *surface; uint32_t id; } contacts[32];
};
static void text_focus(struct server *, struct surface *);
static bool text_init(struct server *);
static void text_command(struct server *, const uint8_t *, const uint8_t *, size_t);
static void touch_publish(struct surface *);
static void touch_cancel_surface(struct surface *);
static void touch_command(struct server *, struct surface *, const uint8_t *);
static void seat_touch(struct wl_client *, struct wl_resource *, uint32_t);
static void keyboard_publish(struct surface *);
static void keyboard_focus(struct server *, struct surface *);
static void keyboard_close_host(struct server *);
static void seat_keyboard(struct wl_client *, struct wl_resource *, uint32_t);
static void keyboard_command(struct server *, struct surface *, const uint8_t *);
static void input_state(struct surface *s);
static void input_commit(struct surface *s);
static void input_destroy(struct surface *s);
static void input_unmap(struct surface *s);
static bool input_init(struct server *s);
static void input_cursor_pixels(struct surface *s, int w, int h, int lw,
                                int lh, const uint8_t *pixels);
static void bind_seat(struct wl_client *, void *, uint32_t, uint32_t);
