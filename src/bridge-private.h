/* Shared state for the private server modules; bridge-helper owns allocation. */
#define MAX_DIMENSION 4096
#define MAX_BYTES (16u * 1024u * 1024u)
#define MAX_OUTPUTS 16
struct monitor {
  struct server *server;
  char name[128];
  int x, y, width, height, pixel_width, pixel_height, scale;
};
struct server {
  struct wl_display *display;
  struct wl_list outputs, frames;
  struct wl_event_source *stdout_source;
  size_t queued_bytes;
  unsigned queued_records;
  int width, height;
  struct monitor monitors[MAX_OUTPUTS];
  unsigned monitor_count, default_monitor;
  uint32_t next_id;
  unsigned positioner_count;
  uint64_t next_popup_order;
  struct input input;
};
struct output_frame {
  struct wl_list link;
  uint8_t *bytes;
  size_t length, offset;
  struct output_frame **replace_slot;
};
struct output {
  struct wl_resource *resource;
  struct monitor *monitor;
  struct wl_list link;
};
struct callback {
  struct wl_resource *resource;
  struct surface *surface;
  struct wl_list link;
};
struct damage_box {
  bool set;
  int x1, y1, x2, y2;
};
struct configuration {
  uint32_t serial;
  struct wl_list link;
};
struct state {
  uint32_t width, height, anchor;
  int32_t top, right, bottom, left;
  int scale;
  bool source_set, destination_set;
  wl_fixed_t source_x, source_y, source_width, source_height;
  int destination_width, destination_height;
  uint32_t keyboard_mode;
};
struct surface {
  struct popup *popup;
  struct server *server;
  struct wl_resource *resource, *layer, *buffer;
  struct wl_listener buffer_destroy;
  struct wl_list callbacks, configurations;
  struct wl_list ready_callbacks, paint_callbacks;
  unsigned callback_count;
  uint32_t paint_cookie;
  struct output_frame *replaceable;
  struct damage_box damage;
  bool surface_damage;
  uint32_t pixel_format;
  struct state pending, current;
  uint32_t id, serial, acked;
  bool attached, role, committed, entered, dirty;
  struct wl_list input_link;
  pixman_region32_t pending_input, current_input;
  pixman_region32_t published_input;
  bool pending_infinite, current_infinite, mapped, cursor_role;
  bool published, published_eligible, published_infinite;
  int published_x, published_y, published_width, published_height;
  uint32_t revision;
  int x, y, width, height;
  size_t pixel_bytes;
  int pixel_width, pixel_height;
  struct monitor *selected_output, *entered_output;
  struct wl_resource *fractional, *viewport;
  uint32_t preferred_scale;
  bool viewport_published;
  int32_t published_viewport[8];
  bool keyboard_published, keyboard_eligible;
  uint32_t published_keyboard_mode, published_keymap_generation;
  bool touch_published, touch_eligible;
  uint32_t touch_revision;
  uint32_t published_touch_client;
};
