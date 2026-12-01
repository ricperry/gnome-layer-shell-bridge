#include <locale.h>
#include <xkbcommon/xkbcommon.h>
#include <xkbcommon/xkbcommon-compose.h>
#include <pango/pangocairo.h>
#include "text-input-unstable-v3-client.h"
struct demo_chat {
  bool enabled, focused, dirty;
  struct wl_keyboard *keyboard;
  struct xkb_context *context;
  struct xkb_keymap *keymap;
  struct xkb_state *state;
  struct xkb_compose_table *table;
  struct xkb_compose_state *compose;
  char text[1024];
  int32_t rate, delay;
  int repeat_code;
  int64_t repeat_at;
  unsigned redraws;
  bool ime, ime_active, pending_preedit_set, pending_commit_set, rect_dirty;
  struct zwp_text_input_manager_v3 *text_manager;
  struct zwp_text_input_v3 *text_input;
  char preedit[4001], pending_preedit[4001], pending_commit[4001];
  int32_t preedit_begin, preedit_end, pending_begin, pending_end, caret[4];
  uint32_t delete_before, delete_after, text_serial;
  PangoLayout *layout;
};
static void chat_ime_state(struct demo_chat *);
static int64_t milliseconds(void);
static void chat_text(struct demo_chat *c, uint32_t code) {
  if (!c->state || !c->focused) return;
  xkb_keysym_t sym = xkb_state_key_get_one_sym(c->state, code + 8);
  size_t length = strlen(c->text);
  if (sym == XKB_KEY_BackSpace) {
    if (length) { do {length--;} while (length && ((unsigned char)c->text[length] & 0xc0) == 0x80); c->text[length] = 0; }
  } else if (sym == XKB_KEY_Return) {
    printf("CHAT_SUBMIT %s\n", c->text); c->text[0] = 0;
  } else if (!xkb_state_mod_name_is_active(c->state, XKB_MOD_NAME_CTRL, XKB_STATE_MODS_EFFECTIVE) &&
             !xkb_state_mod_name_is_active(c->state, "Mod1", XKB_STATE_MODS_EFFECTIVE) &&
             !xkb_state_mod_name_is_active(c->state, "Mod4", XKB_STATE_MODS_EFFECTIVE)) {
    char value[128] = {0};
    if (c->compose) xkb_compose_state_feed(c->compose, sym);
    enum xkb_compose_status status = c->compose ? xkb_compose_state_get_status(c->compose) : XKB_COMPOSE_NOTHING;
    if (status == XKB_COMPOSE_COMPOSED) { xkb_compose_state_get_utf8(c->compose, value, sizeof value); xkb_compose_state_reset(c->compose); }
    else if (status == XKB_COMPOSE_CANCELLED) xkb_compose_state_reset(c->compose);
    else if (status != XKB_COMPOSE_COMPOSING) xkb_state_key_get_utf8(c->state, code + 8, value, sizeof value);
    size_t n = strlen(value);
    if (n && (unsigned char)value[0] >= 32 && length + n < sizeof c->text) memcpy(c->text + length, value, n + 1);
  }
  c->dirty = true; printf("CHAT_TEXT %s\n", c->text); fflush(stdout);
  if (c->ime_active) {
    zwp_text_input_v3_set_text_change_cause(c->text_input, ZWP_TEXT_INPUT_V3_CHANGE_CAUSE_OTHER);
    chat_ime_state(c);
  }
}
static void chat_keymap(void *data, struct wl_keyboard *keyboard, uint32_t format, int fd, uint32_t size) {
  struct demo_chat *c = data;
  void *bytes = size && size <= 4 * 1024 * 1024 ? mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0) : MAP_FAILED;
  if (bytes != MAP_FAILED && format == WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1 && ((char *)bytes)[size - 1] == 0) {
    struct xkb_keymap *map = xkb_keymap_new_from_string(c->context, bytes, XKB_KEYMAP_FORMAT_TEXT_V1, XKB_KEYMAP_COMPILE_NO_FLAGS);
    struct xkb_state *state = map ? xkb_state_new(map) : NULL;
    if (state) {
      if (c->state) xkb_state_unref(c->state);
      if (c->keymap) xkb_keymap_unref(c->keymap);
      c->state = state; c->keymap = map;
      printf("CHAT_KEYMAP %u %u\n", size, xkb_keymap_num_layouts(map));
    } else if (map) xkb_keymap_unref(map);
  }
  if (bytes != MAP_FAILED) munmap(bytes, size);
  close(fd); fflush(stdout);
}
static void chat_enter(void *data, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s, struct wl_array *keys) {
  struct demo_chat *c = data; c->focused = true; c->dirty = true;
  puts("CHAT_FOCUS_IN"); fflush(stdout);
}
static void chat_leave(void *data, struct wl_keyboard *k, uint32_t serial, struct wl_surface *s) {
  struct demo_chat *c = data; c->focused = false; c->dirty = true; c->repeat_code = -1;
  if (c->state) xkb_state_update_mask(c->state, 0, 0, 0, 0, 0, 0);
  if (c->compose) xkb_compose_state_reset(c->compose);
  puts("CHAT_FOCUS_OUT"); fflush(stdout);
}
static void chat_key(void *data, struct wl_keyboard *k, uint32_t serial, uint32_t time, uint32_t code, uint32_t state) {
  struct demo_chat *c = data;
  printf("CHAT_KEY_%s %u\n", state ? "DOWN" : "UP", code); fflush(stdout);
  if (!state) { if (c->repeat_code == (int)code) c->repeat_code = -1; return; }
  chat_text(c, code);
  if (c->keymap && c->rate > 0 && xkb_keymap_key_repeats(c->keymap, code + 8)) {
    c->repeat_code = code; c->repeat_at = milliseconds() + c->delay;
  }
}
static void chat_modifiers(void *data, struct wl_keyboard *k, uint32_t serial, uint32_t depressed, uint32_t latched, uint32_t locked, uint32_t group) {
  struct demo_chat *c = data;
  if (c->state) xkb_state_update_mask(c->state, depressed, latched, locked, 0, 0, group);
  printf("CHAT_MODIFIERS %u %u %u %u\n", depressed, latched, locked, group); fflush(stdout);
}
static void chat_repeat(void *data, struct wl_keyboard *k, int32_t rate, int32_t delay) {
  struct demo_chat *c = data; c->rate = rate; c->delay = delay;
  if (rate <= 0) c->repeat_code = -1;
  printf("CHAT_REPEAT_INFO %d %d\n", rate, delay); fflush(stdout);
}
static const struct wl_keyboard_listener chat_keyboard_listener = {chat_keymap,chat_enter,chat_leave,chat_key,chat_modifiers,chat_repeat};
static void chat_capabilities(void *data, struct wl_seat *seat, uint32_t caps) {
  struct demo_chat *c = data;
  if ((caps & WL_SEAT_CAPABILITY_KEYBOARD) && !c->keyboard) {
    c->keyboard = wl_seat_get_keyboard(seat); wl_keyboard_add_listener(c->keyboard, &chat_keyboard_listener, c);
  }
}
static void chat_seat_name(void *d, struct wl_seat *s, const char *n) {}
static const struct wl_seat_listener chat_seat_listener = {chat_capabilities, chat_seat_name};
static void chat_ime_state(struct demo_chat *c) {
  if (!c->ime_active) return;
  uint32_t cursor = strlen(c->text);
  zwp_text_input_v3_set_surrounding_text(c->text_input, c->text, cursor, cursor);
  zwp_text_input_v3_set_content_type(c->text_input, 0, ZWP_TEXT_INPUT_V3_CONTENT_PURPOSE_NORMAL);
  zwp_text_input_v3_set_cursor_rectangle(c->text_input, c->caret[0], c->caret[1], c->caret[2] ? c->caret[2] : 1, c->caret[3] ? c->caret[3] : 26);
  zwp_text_input_v3_commit(c->text_input); c->text_serial++;
  c->rect_dirty = false;
}
static void ime_enter(void *data, struct zwp_text_input_v3 *t, struct wl_surface *surface) {
  struct demo_chat *c = data; c->ime_active = true;
  zwp_text_input_v3_enable(t); chat_ime_state(c); puts("IME_ENTER"); fflush(stdout);
}
static void ime_leave(void *data, struct zwp_text_input_v3 *t, struct wl_surface *surface) {
  struct demo_chat *c = data; c->ime_active = false; c->preedit[0] = c->pending_preedit[0] = c->pending_commit[0] = 0;
  c->pending_commit_set = c->pending_preedit_set = false; c->delete_before = c->delete_after = 0; c->dirty = true;
  puts("IME_LEAVE"); fflush(stdout);
}
static void ime_preedit(void *data, struct zwp_text_input_v3 *t, const char *text, int32_t begin, int32_t end) {
  struct demo_chat *c = data; if (!text) text = "";
  if (strlen(text) >= sizeof c->pending_preedit) return;
  strcpy(c->pending_preedit, text); c->pending_begin = begin; c->pending_end = end; c->pending_preedit_set = true;
  printf("IME_PREEDIT %s\n", text); fflush(stdout);
}
static void ime_commit(void *data, struct zwp_text_input_v3 *t, const char *text) {
  struct demo_chat *c = data; if (!text) text = "";
  if (strlen(text) >= sizeof c->pending_commit) return;
  strcpy(c->pending_commit, text); c->pending_commit_set = true;
  printf("IME_COMMIT %s\n", text); fflush(stdout);
}
static void ime_delete(void *data, struct zwp_text_input_v3 *t, uint32_t before, uint32_t after) {
  struct demo_chat *c = data; c->delete_before = before; c->delete_after = after;
}
static void ime_done(void *data, struct zwp_text_input_v3 *t, uint32_t serial) {
  struct demo_chat *c = data; size_t n = strlen(c->text);
  if (!c->ime_active) return;
  if (c->delete_before <= n && !c->delete_after &&
      (c->delete_before == 0 || ((unsigned char)c->text[n - c->delete_before] & 0xc0) != 0x80)) {
    n -= c->delete_before; c->text[n] = 0;
  }
  if (c->pending_commit_set && n + strlen(c->pending_commit) < sizeof c->text) strcat(c->text, c->pending_commit);
  if (c->pending_preedit_set) {
    strcpy(c->preedit, c->pending_preedit); c->preedit_begin = c->pending_begin; c->preedit_end = c->pending_end;
  }
  c->pending_commit[0] = c->pending_preedit[0] = 0;
  c->pending_commit_set = c->pending_preedit_set = false; c->delete_before = c->delete_after = 0;
  c->dirty = true;
  printf("IME_DONE %u TEXT %s\n", serial, c->text); fflush(stdout);
  if (serial == c->text_serial) chat_ime_state(c);
}
static const struct zwp_text_input_v3_listener ime_listener = {ime_enter, ime_leave, ime_preedit, ime_commit, ime_delete, ime_done};
static void chat_ime_create(struct demo_chat *c, struct wl_seat *seat) {
  if (!c->ime || !c->text_manager || !seat) return;
  c->text_input = zwp_text_input_manager_v3_get_text_input(c->text_manager, seat);
  zwp_text_input_v3_add_listener(c->text_input, &ime_listener, c);
}
static void chat_draw(cairo_surface_t *image, struct demo_chat *c, int w, int h) {
  cairo_t *cr = cairo_create(image);
  cairo_set_source_rgba(cr, .06, .08, .12, .97); cairo_paint(cr);
  cairo_set_source_rgb(cr, c->focused ? .25 : .45, c->focused ? .9 : .55, .8);
  cairo_rectangle(cr, 0, 0, w, 4); cairo_fill(cr);
  cairo_select_font_face(cr, "sans-serif", CAIRO_FONT_SLANT_NORMAL, CAIRO_FONT_WEIGHT_NORMAL);
  cairo_set_font_size(cr, 16); cairo_move_to(cr, 18, 30);
  cairo_show_text(cr, c->focused ? "Chat - Escape returns to your app" : "Chat - Super+F10 to type");
  cairo_rectangle(cr, 14, 40, w - 28, h - 52); cairo_clip(cr);
  cairo_set_source_rgb(cr, 1, 1, 1); cairo_set_font_size(cr, 22); cairo_move_to(cr, 18, 74);
  if (!c->ime) cairo_show_text(cr, c->text[0] ? c->text : "Type a message...");
  else {
    char display[5025]; snprintf(display, sizeof display, "%s%s", c->text, c->preedit);
    if (!c->layout) {
      c->layout = pango_cairo_create_layout(cr);
      PangoFontDescription *font = pango_font_description_from_string("Sans");
      pango_font_description_set_absolute_size(font, 22 * PANGO_SCALE);
      pango_layout_set_font_description(c->layout, font); pango_font_description_free(font);
    }
    pango_cairo_update_layout(cr, c->layout); pango_layout_set_text(c->layout, display, -1);
    PangoAttrList *attrs = pango_attr_list_new(); size_t start = strlen(c->text), preedit_length = strlen(c->preedit);
    if (preedit_length) {
      PangoAttribute *underline = pango_attr_underline_new(PANGO_UNDERLINE_SINGLE);
      underline->start_index = start; underline->end_index = start + preedit_length; pango_attr_list_insert(attrs, underline);
    }
    pango_layout_set_attributes(c->layout, attrs); pango_attr_list_unref(attrs);
    int index = start + (c->preedit_begin >= 0 && (size_t)c->preedit_begin <= preedit_length ? c->preedit_begin : 0);
    PangoRectangle pos; pango_layout_get_cursor_pos(c->layout, index, &pos, NULL);
    int scroll = pos.x / PANGO_SCALE > w - 40 ? pos.x / PANGO_SCALE - (w - 40) : 0;
    cairo_move_to(cr, 18 - scroll, 48); pango_cairo_show_layout(cr, c->layout);
    int32_t caret[4] = {18 + pos.x / PANGO_SCALE - scroll, 48 + pos.y / PANGO_SCALE, 1, pos.height / PANGO_SCALE};
    if (memcmp(caret, c->caret, sizeof caret)) {memcpy(c->caret, caret, sizeof caret); c->rect_dirty = true;}
    if (c->focused && c->preedit_begin >= 0) {
      cairo_set_source_rgb(cr, .3, 1, .8); cairo_rectangle(cr, caret[0], caret[1], 1, caret[3]); cairo_fill(cr);
    }
  }
  cairo_destroy(cr); cairo_surface_flush(image);
  printf("CHAT_REDRAW %u\n", ++c->redraws); fflush(stdout);
}
