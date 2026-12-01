/* Paint callbacks are scheduling hints, not physical-presentation feedback.
 * Three lists keep requests made after a commit out of an older paint batch. */
static void move_callbacks(struct wl_list *from, struct wl_list *to) {
  if (!wl_list_empty(from)) wl_list_insert_list(to->prev, from);
  wl_list_init(from);
}
static void destroy_callbacks(struct wl_list *list) {
  struct callback *cb, *next;
  wl_list_for_each_safe(cb, next, list, link) wl_resource_destroy(cb->resource);
}
static void complete_callbacks(struct wl_list *list, uint32_t time) {
  struct callback *cb, *next;
  wl_list_for_each_safe(cb, next, list, link) {
    wl_callback_send_done(cb->resource, time);
    wl_resource_destroy(cb->resource);
  }
}
static void request_paint(struct surface *s) {
  if (!s->mapped || wl_list_empty(&s->ready_callbacks) ||
      !wl_list_empty(&s->paint_callbacks)) return;
  move_callbacks(&s->ready_callbacks, &s->paint_callbacks);
  if (!++s->paint_cookie) ++s->paint_cookie;
  uint8_t header[40] = {'L', 'S', 'B', '2'};
  put32(header + 4, s->id);
  put32(header + 16, s->paint_cookie);
  put32(header + 36, LSB_PAINT);
  queue_record(s->server, header, NULL, 0);
}
static void finish_callbacks(struct surface *s) {
  if (!s->server->input.enabled || !surface_overlay(s)) {
    struct timespec now;
    clock_gettime(CLOCK_MONOTONIC, &now);
    complete_callbacks(&s->callbacks, (uint32_t)((uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000));
    return;
  }
  move_callbacks(&s->callbacks, &s->ready_callbacks);
  request_paint(s);
}
static void paint_ack(struct surface *s, uint32_t cookie, uint32_t time) {
  if (!s || !s->mapped || cookie != s->paint_cookie || wl_list_empty(&s->paint_callbacks)) return;
  complete_callbacks(&s->paint_callbacks, time);
  request_paint(s);
}
static void render_forget(struct surface *s) {
  forget_replaceable(s);
  ++s->paint_cookie;
  move_callbacks(&s->paint_callbacks, &s->ready_callbacks);
}
static void damage_buffer(struct wl_client *client, struct wl_resource *r,
                          int32_t x, int32_t y, int32_t width, int32_t height) {
  struct surface *s = wl_resource_get_user_data(r);
  int64_t right = (int64_t)x + width, bottom = (int64_t)y + height;
  if (x < 0) x = 0;
  if (y < 0) y = 0;
  if (right > MAX_DIMENSION) right = MAX_DIMENSION;
  if (bottom > MAX_DIMENSION) bottom = MAX_DIMENSION;
  if (width <= 0 || height <= 0 || right <= x || bottom <= y) return;
  struct damage_box *b = &s->damage;
  if (!b->set) *b = (struct damage_box){true, x, y, right, bottom};
  else {
    if (x < b->x1) b->x1 = x;
    if (y < b->y1) b->y1 = y;
    if (right > b->x2) b->x2 = right;
    if (bottom > b->y2) b->y2 = bottom;
  }
}
static void emit_patch(struct surface *s, int x, int y, int width, int height,
                        const uint8_t *pixels) {
  uint8_t header[40] = {'L', 'S', 'B', '2'};
  put32(header + 4, s->id);
  put32(header + 8, x); put32(header + 12, y);
  put32(header + 16, s->pixel_width); put32(header + 20, s->pixel_height);
  put32(header + 24, width); put32(header + 28, height);
  put32(header + 36, LSB_PATCH);
  queue_record(s->server, header, pixels, (uint32_t)width * height * 4);
}

static void reset_layer_state(struct surface *s) {
  s->serial = s->acked = 0;
  s->dirty = false;
  struct configuration *cfg, *next;
  wl_list_for_each_safe(cfg, next, &s->configurations, link) {
    wl_list_remove(&cfg->link); free(cfg);
  }
  struct output *output;
  wl_list_for_each(output, &s->server->outputs, link)
    if (output->monitor == s->entered_output &&
        wl_resource_get_client(output->resource) == wl_resource_get_client(s->resource))
      wl_surface_send_leave(s->resource, output->resource);
  s->entered_output = NULL; s->entered = false;
  // Reset only layer role state. Buffer scale/viewport/input are wl_surface state.
  s->pending.width = s->pending.height = s->pending.anchor = 0;
  s->pending.top = s->pending.right = s->pending.bottom = s->pending.left = 0;
  s->pending.keyboard_mode = 0;
  s->current = s->pending;
}
