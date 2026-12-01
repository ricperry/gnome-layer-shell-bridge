static bool has_touch(struct surface *s) {
  struct touch *t; wl_list_for_each(t, &s->server->input.touches, link)
    if (wl_resource_get_client(t->resource) == wl_resource_get_client(s->resource)) return true;
  return false;
}
static uint32_t touch_client_id(struct surface *s) {
  struct touch *t; wl_list_for_each(t, &s->server->input.touches, link)
    if (wl_resource_get_client(t->resource) == wl_resource_get_client(s->resource)) return t->client_id;
  return 0;
}
static void touch_publish(struct surface *s) {
  struct input *in = &s->server->input;
  if (!in->enabled || !surface_overlay(s)) return;
  bool eligible = s->mapped && has_touch(s);
  uint32_t client_id = touch_client_id(s);
  if (s->touch_published && s->touch_eligible == eligible && s->touch_revision == s->revision && s->published_touch_client == client_id) return;
  int n = 0; pixman_box32_t *rects = pixman_region32_rectangles(&s->current_input, &n);
  uint32_t size = 12 + n * 16; uint8_t *data = malloc(size);
  if (!data) {wl_display_terminate(s->server->display); return;}
  put32(data, s->current_infinite); put32(data + 4, n);
  put32(data + 8, touch_client_id(s));
  for (int i = 0; i < n; i++) {
    put32(data + 12 + 16 * i, rects[i].x1); put32(data + 16 + 16 * i, rects[i].y1);
    put32(data + 20 + 16 * i, rects[i].x2 - rects[i].x1); put32(data + 24 + 16 * i, rects[i].y2 - rects[i].y1);
  }
  uint8_t h[40] = {'L','S','B','2'}; put32(h + 4, s->id); put32(h + 8, s->x); put32(h + 12, s->y);
  put32(h + 16, s->revision); put32(h + 20, eligible); put32(h + 24, s->width); put32(h + 28, s->height);
  put32(h + 36, LSB_TOUCH); queue_record(s->server, h, data, size); free(data);
  s->touch_published = true; s->touch_eligible = eligible; s->touch_revision = s->revision;
  s->published_touch_client = client_id;
}
static void touch_cancel_surface(struct surface *s) {
  struct input *in = &s->server->input; bool active = false;
  for (unsigned i = 0; i < 32; i++) if (in->contacts[i].surface == s) active = true;
  if (!active) return;
  struct wl_client *client = wl_resource_get_client(s->resource);
  struct touch *t; wl_list_for_each(t, &in->touches, link)
    if (wl_resource_get_client(t->resource) == client) wl_touch_send_cancel(t->resource);
  for (unsigned i = 0; i < 32; i++) if (in->contacts[i].surface &&
      wl_resource_get_client(in->contacts[i].surface->resource) == client) in->contacts[i].surface = NULL;
}
static void touch_destroy(struct wl_resource *r) {
  struct touch *t = wl_resource_get_user_data(r); struct server *server = t->server;
  struct wl_client *client = wl_resource_get_client(r); wl_list_remove(&t->link); free(t);
  uint32_t epoch = ++server->input.next_touch_client;
  struct touch *other; wl_list_for_each(other, &server->input.touches, link)
    if (wl_resource_get_client(other->resource) == client) other->client_id = epoch;
  struct surface *s; wl_list_for_each(s, &server->input.surfaces, input_link)
    if (wl_resource_get_client(s->resource) == client) {touch_cancel_surface(s); touch_publish(s);}
}
static const struct wl_touch_interface touch_impl = {.release = destroy_request};
static void seat_touch(struct wl_client *c, struct wl_resource *seat, uint32_t id) {
  struct server *server = wl_resource_get_user_data(seat);
  if (wl_list_length(&server->input.touches) >= 64) {wl_client_post_no_memory(c); return;}
  struct touch *t = calloc(1, sizeof *t); if (!t) {wl_client_post_no_memory(c); return;}
  struct surface *s; wl_list_for_each(s, &server->input.surfaces, input_link)
    if (wl_resource_get_client(s->resource) == c) touch_cancel_surface(s);
  t->client_id = ++server->input.next_touch_client;
  struct touch *other; wl_list_for_each(other, &server->input.touches, link)
    if (wl_resource_get_client(other->resource) == c) other->client_id = t->client_id;
  t->server = server; t->resource = wl_resource_create(c, &wl_touch_interface, wl_resource_get_version(seat), id);
  if (!t->resource) {free(t); wl_client_post_no_memory(c); return;}
  wl_list_insert(server->input.touches.prev, &t->link);
  wl_resource_set_implementation(t->resource, &touch_impl, t, touch_destroy);
  wl_list_for_each(s, &server->input.surfaces, input_link)
    if (wl_resource_get_client(s->resource) == c) touch_publish(s);
}
static void touch_command(struct server *server, struct surface *s, const uint8_t *b) {
  if (!s) return;
  if (!has_touch(s) || touch_client_id(s) != get32(b + 36)) return;
  struct input *in = &server->input; uint32_t op = get32(b + 4), id = get32(b + 28), time = get32(b + 16);
  if (op == LSI_TOUCH_CANCEL) {touch_cancel_surface(s); return;}
  if (id >= 32) return;
  wl_fixed_t x = get32(b + 20), y = get32(b + 24);
  if (op == LSI_TOUCH_DOWN) {
    if (in->contacts[id].surface || !s->mapped || !has_touch(s) || s->revision != get32(b + 12) ||
        x < 0 || y < 0 || wl_fixed_to_double(x) >= s->width || wl_fixed_to_double(y) >= s->height ||
        (!s->current_infinite && !pixman_region32_contains_point(&s->current_input, wl_fixed_to_int(x), wl_fixed_to_int(y), NULL))) return;
    if (in->menu_top && popup_root(s) != popup_root(in->menu_top)) return;
    in->contacts[id].surface = s;
  } else if (in->contacts[id].surface != s) return;
  uint32_t serial = wl_display_next_serial(server->display);
  if (op == LSI_TOUCH_DOWN) popup_press(s, serial);
  struct touch *t; wl_list_for_each(t, &in->touches, link) {
    if (wl_resource_get_client(t->resource) != wl_resource_get_client(s->resource)) continue;
    if (op == LSI_TOUCH_DOWN) wl_touch_send_down(t->resource, serial, time, s->resource, id, x, y);
    else if (op == LSI_TOUCH_MOTION) wl_touch_send_motion(t->resource, time, id, x, y);
    else if (op == LSI_TOUCH_UP) wl_touch_send_up(t->resource, serial, time, id);
    wl_touch_send_frame(t->resource);
  }
  if (op == LSI_TOUCH_UP) in->contacts[id].surface = NULL;
}
