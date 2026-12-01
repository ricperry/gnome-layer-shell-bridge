/* Surface-local crop/destination state is committed with the wl_surface.
 * Only metadata is retained here; full uploaded pixels remain owned by Shell. */
static bool surface_geometry(struct surface *s, int width, int height) {
  struct state *p = &s->current;
  int64_t sw = (int64_t)width * 256, sh = (int64_t)height * 256;
  if (p->source_set) {
    sw = (int64_t)p->source_width * p->scale;
    sh = (int64_t)p->source_height * p->scale;
    if ((int64_t)p->source_x * p->scale + sw > (int64_t)width * 256 ||
        (int64_t)p->source_y * p->scale + sh > (int64_t)height * 256) {
      wl_resource_post_error(s->viewport, WP_VIEWPORT_ERROR_OUT_OF_BUFFER, "viewport outside buffer");
      return false;
    }
  }
  if (p->destination_set) {
    s->width = p->destination_width;
    s->height = p->destination_height;
  } else {
    if (sw % (256 * p->scale) || sh % (256 * p->scale)) {
      wl_resource_post_error(s->viewport ? s->viewport : s->resource,
          s->viewport ? WP_VIEWPORT_ERROR_BAD_SIZE : WL_SURFACE_ERROR_INVALID_SIZE,
          "noninteger surface size without viewport destination");
      return false;
    }
    s->width = sw / (256 * p->scale);
    s->height = sh / (256 * p->scale);
  }
  return true;
}
static void viewport_publish(struct surface *s) {
  if (!s->server->input.enabled || !surface_overlay(s) || !s->mapped) return;
  struct state *p = &s->current;
  int32_t state[8] = {s->pixel_width, s->pixel_height, s->width, s->height,
    p->source_set ? p->source_x * p->scale : 0,
    p->source_set ? p->source_y * p->scale : 0,
    p->source_set ? p->source_width * p->scale : s->pixel_width * 256,
    p->source_set ? p->source_height * p->scale : s->pixel_height * 256};
  if (s->viewport_published && !memcmp(state, s->published_viewport, sizeof state)) return;
  uint8_t h[40] = {'L','S','B','2'}, payload[16];
  put32(h + 4, s->id);
  put32(h + 8, s->x); put32(h + 12, s->y);
  put32(h + 16, s->pixel_width); put32(h + 20, s->pixel_height);
  put32(h + 24, s->width); put32(h + 28, s->height);
  put32(h + 36, 5);
  for (unsigned i = 0; i < 4; i++) put32(payload + i * 4, state[i + 4]);
  queue_record(s->server, h, payload, sizeof payload);
  memcpy(s->published_viewport, state, sizeof state);
  s->viewport_published = true;
}
static void fractional_destroy(struct wl_resource *r) {
  struct surface *s = wl_resource_get_user_data(r);
  if (s) s->fractional = NULL;
}
static const struct wp_fractional_scale_v1_interface fractional_impl = {.destroy = destroy_request};
static void fractional_get(struct wl_client *client, struct wl_resource *manager,
                           uint32_t id, struct wl_resource *surface) {
  struct surface *s = wl_resource_get_user_data(surface);
  if (s->fractional) {
    wl_resource_post_error(manager, WP_FRACTIONAL_SCALE_MANAGER_V1_ERROR_FRACTIONAL_SCALE_EXISTS, "duplicate scale object");
    return;
  }
  s->fractional = wl_resource_create(client, &wp_fractional_scale_v1_interface, 1, id);
  if (!s->fractional) { wl_client_post_no_memory(client); return; }
  wl_resource_set_implementation(s->fractional, &fractional_impl, s, fractional_destroy);
  s->preferred_scale = surface_output(s)->scale;
  wp_fractional_scale_v1_send_preferred_scale(s->fractional, s->preferred_scale);
}
static const struct wp_fractional_scale_manager_v1_interface fractional_manager_impl = {
  .destroy = destroy_request, .get_fractional_scale = fractional_get};
static void fractional_bind(struct wl_client *c, void *data, uint32_t version, uint32_t id) {
  struct wl_resource *r = wl_resource_create(c, &wp_fractional_scale_manager_v1_interface, 1, id);
  if (!r) { wl_client_post_no_memory(c); return; }
  wl_resource_set_implementation(r, &fractional_manager_impl, data, NULL);
}
static void viewport_destroy(struct wl_resource *r) {
  struct surface *s = wl_resource_get_user_data(r);
  if (s) {
    s->viewport = NULL;
    s->pending.source_set = s->pending.destination_set = false;
  }
}
static struct surface *viewport_surface(struct wl_resource *r) {
  struct surface *s = wl_resource_get_user_data(r);
  if (!s) wl_resource_post_error(r, WP_VIEWPORT_ERROR_NO_SURFACE, "surface destroyed");
  return s;
}
static void viewport_source(struct wl_client *client, struct wl_resource *r,
                            wl_fixed_t x, wl_fixed_t y, wl_fixed_t width, wl_fixed_t height) {
  struct surface *s = viewport_surface(r);
  if (!s) return;
  if (x == -256 && y == -256 && width == -256 && height == -256) {
    s->pending.source_set = false; return;
  }
  if (x < 0 || y < 0 || width <= 0 || height <= 0 ||
      x > MAX_DIMENSION * 256 || y > MAX_DIMENSION * 256 ||
      width > MAX_DIMENSION * 256 || height > MAX_DIMENSION * 256) {
    wl_resource_post_error(r, WP_VIEWPORT_ERROR_BAD_VALUE, "invalid source"); return;
  }
  s->pending.source_set = true;
  s->pending.source_x = x; s->pending.source_y = y;
  s->pending.source_width = width; s->pending.source_height = height;
}
static void viewport_destination(struct wl_client *client, struct wl_resource *r,
                                 int32_t width, int32_t height) {
  struct surface *s = viewport_surface(r);
  if (!s) return;
  if (width == -1 && height == -1) { s->pending.destination_set = false; return; }
  if (width <= 0 || height <= 0 || width > MAX_DIMENSION || height > MAX_DIMENSION) {
    wl_resource_post_error(r, WP_VIEWPORT_ERROR_BAD_VALUE, "invalid destination"); return;
  }
  s->pending.destination_set = true;
  s->pending.destination_width = width; s->pending.destination_height = height;
}
static const struct wp_viewport_interface viewport_impl = {
  .destroy = destroy_request, .set_source = viewport_source, .set_destination = viewport_destination};
static void viewport_get(struct wl_client *client, struct wl_resource *manager,
                         uint32_t id, struct wl_resource *surface) {
  struct surface *s = wl_resource_get_user_data(surface);
  if (s->viewport) {
    wl_resource_post_error(manager, WP_VIEWPORTER_ERROR_VIEWPORT_EXISTS, "duplicate viewport"); return;
  }
  s->viewport = wl_resource_create(client, &wp_viewport_interface, 1, id);
  if (!s->viewport) { wl_client_post_no_memory(client); return; }
  wl_resource_set_implementation(s->viewport, &viewport_impl, s, viewport_destroy);
}
static const struct wp_viewporter_interface viewporter_impl = {.destroy = destroy_request, .get_viewport = viewport_get};
static void viewporter_bind(struct wl_client *c, void *data, uint32_t version, uint32_t id) {
  struct wl_resource *r = wl_resource_create(c, &wp_viewporter_interface, 1, id);
  if (!r) { wl_client_post_no_memory(c); return; }
  wl_resource_set_implementation(r, &viewporter_impl, data, NULL);
}
static bool scale_protocols_init(struct server *s) {
  // LSB1 capture consumers do not understand crop metadata; preserve that mode.
  return !s->input.enabled ||
    (wl_global_create(s->display, &wp_fractional_scale_manager_v1_interface, 1, s, fractional_bind) &&
     wl_global_create(s->display, &wp_viewporter_interface, 1, s, viewporter_bind));
}
