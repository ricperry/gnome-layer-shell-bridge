/* text-input-v3 state is independent of pointer/touch device subscriptions. */
#include "text-input-unstable-v3-server.h"
#include <glib.h>
struct text_state {
  char surrounding[4001];
  int32_t cursor, anchor, rect[4];
  uint32_t hints, purpose;
  uint32_t cause;
  bool has_surrounding, has_rect;
};
struct text_input {
  struct server *server;
  struct wl_resource *resource;
  struct surface *surface;
  struct wl_list link;
  struct text_state current, pending;
  uint32_t id, serial, epoch;
  int pending_enable;
  bool enabled;
};
static bool text_boundary(const char *text, int32_t index) {
  size_t n = strlen(text);
  return index >= 0 && (size_t)index <= n && ((size_t)index == n || ((unsigned char)text[index] & 0xc0) != 0x80);
}
static void text_publish(struct text_input *t) {
  if (!t->surface) return;
  uint8_t h[40] = {'L','S','B','2'}, data[4029];
  struct text_state *s = &t->current;
  put32(h + 4, t->surface->id); put32(h + 8, t->id); put32(h + 12, t->epoch);
  put32(h + 16, t->serial); put32(h + 20, t->enabled | (s->has_surrounding ? 2 : 0) | (s->has_rect ? 4 : 0));
  put32(h + 24, s->hints); put32(h + 28, s->purpose); put32(h + 36, LSB_TEXT);
  put32(data, s->cursor); put32(data + 4, s->anchor);
  for (unsigned i = 0; i < 4; i++) put32(data + 8 + 4 * i, s->rect[i]);
  put32(data + 24, s->cause);
  size_t n = strlen(s->surrounding) + 1; memcpy(data + 28, s->surrounding, n);
  queue_record(t->server, h, data, 28 + n);
}
static void text_deactivate(struct text_input *t) {
  bool active = t->server->input.text_active == t;
  t->enabled = false; t->epoch = ++t->server->input.text_epoch;
  if (t->server->input.text_active == t) t->server->input.text_active = NULL;
  memset(&t->current, 0, sizeof t->current); memset(&t->pending, 0, sizeof t->pending);
  t->pending_enable = -1;
  if (active) text_publish(t);
}
static void text_focus(struct server *server, struct surface *next) {
  struct text_input *t;
  wl_list_for_each(t, &server->input.text_inputs, link) {
    if (t->surface) {
      text_deactivate(t); zwp_text_input_v3_send_leave(t->resource, t->surface->resource); t->surface = NULL;
    }
    if (next && wl_resource_get_client(t->resource) == wl_resource_get_client(next->resource)) {
      t->surface = next; t->epoch = ++server->input.text_epoch;
      zwp_text_input_v3_send_enter(t->resource, next->resource);
    }
  }
}
static void text_destroy(struct wl_resource *r) {
  struct text_input *t = wl_resource_get_user_data(r);
  text_deactivate(t); wl_list_remove(&t->link); free(t);
}
static void text_enable(struct wl_client *c, struct wl_resource *r) {
  struct text_input *t = wl_resource_get_user_data(r);
  if (!t->surface) return;
  memset(&t->pending, 0, sizeof t->pending); t->pending_enable = 1;
}
static void text_disable(struct wl_client *c, struct wl_resource *r) {
  struct text_input *t = wl_resource_get_user_data(r); if (t->surface) t->pending_enable = 0;
}
static void text_surrounding(struct wl_client *c, struct wl_resource *r, const char *text, int32_t cursor, int32_t anchor) {
  struct text_input *t = wl_resource_get_user_data(r);
  if (!t->surface) return;
  if (strlen(text) > 4000 || !g_utf8_validate(text, -1, NULL) ||
      !text_boundary(text, cursor) || !text_boundary(text, anchor)) {
    wl_resource_post_error(r, 0, "invalid UTF-8 surrounding text or byte offsets"); return;
  }
  strcpy(t->pending.surrounding, text); t->pending.cursor = cursor; t->pending.anchor = anchor;
  t->pending.has_surrounding = true;
}
static void text_cause(struct wl_client *c, struct wl_resource *r, uint32_t cause) {
  if (cause > 1) {wl_resource_post_error(r, 0, "invalid change cause"); return;}
  struct text_input *t = wl_resource_get_user_data(r);
  if (t->surface) t->pending.cause = cause;
}
static void text_content(struct wl_client *c, struct wl_resource *r, uint32_t hints, uint32_t purpose) {
  struct text_input *t = wl_resource_get_user_data(r);
  if (!t->surface) return;
  if (hints > 1023 || purpose > 13) {wl_resource_post_error(r, 0, "invalid content type"); return;}
  t->pending.hints = hints; t->pending.purpose = purpose;
}
static void text_rect(struct wl_client *c, struct wl_resource *r, int32_t x, int32_t y, int32_t w, int32_t h) {
  struct text_input *t = wl_resource_get_user_data(r);
  if (!t->surface) return;
  if (w < 0 || h < 0 || w > 32768 || h > 32768 || x < -32768 || x > 32768 || y < -32768 || y > 32768) {
    wl_resource_post_error(r, 0, "invalid cursor rectangle"); return;
  }
  t->pending.rect[0] = x; t->pending.rect[1] = y; t->pending.rect[2] = w; t->pending.rect[3] = h;
  t->pending.has_rect = true;
}
static void text_commit(struct wl_client *c, struct wl_resource *r) {
  struct text_input *t = wl_resource_get_user_data(r); t->serial++;
  if (!t->surface) return;
  if (t->pending_enable == 0) {text_deactivate(t); return;}
  if (t->pending_enable == 1) {
    if (t->server->input.text_active && t->server->input.text_active != t) {t->pending_enable = -1; return;}
    t->enabled = true; t->epoch = ++t->server->input.text_epoch; t->server->input.text_active = t;
  }
  t->current = t->pending; t->pending_enable = -1; t->pending.cause = 0;
  if (t->enabled && t->current.cause == 1) {
    t->epoch = ++t->server->input.text_epoch;
    zwp_text_input_v3_send_preedit_string(t->resource, NULL, 0, 0);
    zwp_text_input_v3_send_done(t->resource, t->serial);
  }
  if (t->enabled) text_publish(t);
}
static const struct zwp_text_input_v3_interface text_impl = {
  .destroy = destroy_request, .enable = text_enable, .disable = text_disable,
  .set_surrounding_text = text_surrounding, .set_text_change_cause = text_cause,
  .set_content_type = text_content, .set_cursor_rectangle = text_rect, .commit = text_commit};
static void text_get(struct wl_client *c, struct wl_resource *manager, uint32_t id, struct wl_resource *seat) {
  struct server *server = wl_resource_get_user_data(manager);
  if (!wl_resource_instance_of(seat, &wl_seat_interface, &seat_impl) || wl_resource_get_user_data(seat) != server ||
      wl_resource_get_client(seat) != c) {wl_resource_post_error(manager, 0, "invalid seat"); return;}
  if (wl_list_length(&server->input.text_inputs) >= 32) {wl_client_post_no_memory(c); return;}
  struct text_input *t = calloc(1, sizeof *t); if (!t) {wl_client_post_no_memory(c); return;}
  t->server = server; t->id = ++server->input.next_text_id; t->pending_enable = -1;
  t->resource = wl_resource_create(c, &zwp_text_input_v3_interface, 1, id);
  if (!t->resource) {free(t); wl_client_post_no_memory(c); return;}
  wl_list_insert(server->input.text_inputs.prev, &t->link);
  wl_resource_set_implementation(t->resource, &text_impl, t, text_destroy);
  if (server->input.keyboard_focus && wl_resource_get_client(server->input.keyboard_focus->resource) == c) {
    t->surface = server->input.keyboard_focus; t->epoch = ++server->input.text_epoch;
    zwp_text_input_v3_send_enter(t->resource, t->surface->resource);
  }
}
static const struct zwp_text_input_manager_v3_interface text_manager_impl = {.destroy = destroy_request, .get_text_input = text_get};
static void text_bind(struct wl_client *c, void *data, uint32_t version, uint32_t id) {
  struct wl_resource *r = wl_resource_create(c, &zwp_text_input_manager_v3_interface, 1, id);
  if (!r) {wl_client_post_no_memory(c); return;}
  wl_resource_set_implementation(r, &text_manager_impl, data, NULL);
}
static bool text_init(struct server *server) {
  return !server->input.enabled || wl_global_create(server->display, &zwp_text_input_manager_v3_interface, 1, server, text_bind);
}
static void text_command(struct server *server, const uint8_t *header, const uint8_t *bytes, size_t size) {
  struct text_input *t = server->input.text_active;
  if (!t || !t->surface || !t->enabled || t->surface != server->input.keyboard_focus ||
      t->surface->id != get32(header + 8) || t->id != get32(header + 28) || t->epoch != get32(header + 32) || size < 12) return;
  uint32_t op = get32(bytes); int32_t a = get32(bytes + 4), b = get32(bytes + 8);
  const char *text = (const char *)bytes + 12;
  if ((op == 1 || op == 2) && (size < 13 || bytes[size - 1] || strlen(text) != size - 13 || !g_utf8_validate(text, -1, NULL))) return;
  if (op == 1 && ((a != -1 && !text_boundary(text, a)) || (b != -1 && !text_boundary(text, b)))) return;
  if (op == 1) zwp_text_input_v3_send_preedit_string(t->resource, text, a, b);
  else if (op == 2) zwp_text_input_v3_send_commit_string(t->resource, text);
  else if (op == 3 && a >= 0 && b >= 0 && a <= t->current.cursor &&
      (size_t)b <= strlen(t->current.surrounding) - t->current.cursor &&
      text_boundary(t->current.surrounding, t->current.cursor - a) && text_boundary(t->current.surrounding, t->current.cursor + b))
    zwp_text_input_v3_send_delete_surrounding_text(t->resource, a, b);
  else if (op == 4) zwp_text_input_v3_send_done(t->resource, get32(header + 16));
}
