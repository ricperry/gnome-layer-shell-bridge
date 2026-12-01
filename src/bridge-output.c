/* Output topology is immutable for a helper generation. Focus changes select
 * the default monitor without disturbing explicit-output clients. */
static struct monitor *surface_output(struct surface *s) {
  if (s->popup && s->popup->parent) return surface_output(s->popup->parent);
  return s->selected_output ? s->selected_output :
      &s->server->monitors[s->server->default_monitor];
}
static void output_enter(struct surface *s) {
  struct monitor *next = surface_output(s);
  if (s->entered_output == next) return;
  struct output *binding;
  wl_list_for_each(binding, &s->server->outputs, link) {
    if (wl_resource_get_client(binding->resource) != wl_resource_get_client(s->resource)) continue;
    if (binding->monitor == s->entered_output)
      wl_surface_send_leave(s->resource, binding->resource);
    if (binding->monitor == next)
      wl_surface_send_enter(s->resource, binding->resource);
  }
  s->entered_output = next;
  s->entered = true;
  if (s->fractional && s->preferred_scale != (uint32_t)next->scale) {
    s->preferred_scale = next->scale;
    wp_fractional_scale_v1_send_preferred_scale(s->fractional, s->preferred_scale);
  }
}
static void output_select(struct server *server, uint32_t index) {
  if (index >= server->monitor_count || index == server->default_monitor) return;
  server->default_monitor = index;
  struct surface *s;
  wl_list_for_each(s, &server->input.surfaces, input_link) {
    if (!s->layer || s->selected_output) continue;
    output_enter(s);
    if (!configure(s)) continue;
    if (s->mapped) {
      if (!place_surface(s)) continue;
      input_state(s);
      viewport_publish(s);
      popup_children(s);
    }
  }
}
static void output_destroy(struct wl_resource *resource) {
  struct output *o = wl_resource_get_user_data(resource);
  wl_list_remove(&o->link);
  free(o);
}
static const struct wl_output_interface output_impl = {.release = destroy_request};
static void bind_output(struct wl_client *client, void *data, uint32_t version,
                        uint32_t id) {
  struct monitor *m = data;
  struct output *o = calloc(1, sizeof *o);
  if (!o) { wl_client_post_no_memory(client); return; }
  o->monitor = m;
  o->resource = wl_resource_create(client, &wl_output_interface, version, id);
  if (!o->resource) { free(o); wl_client_post_no_memory(client); return; }
  wl_list_insert(&m->server->outputs, &o->link);
  wl_resource_set_implementation(o->resource, &output_impl, o, output_destroy);
  wl_output_send_geometry(o->resource, m->x, m->y, 0, 0, WL_OUTPUT_SUBPIXEL_UNKNOWN,
                         "GNOME bridge", m->name, WL_OUTPUT_TRANSFORM_NORMAL);
  wl_output_send_mode(o->resource, WL_OUTPUT_MODE_CURRENT | WL_OUTPUT_MODE_PREFERRED,
                     m->pixel_width, m->pixel_height, 60000);
  if (version >= 2) wl_output_send_scale(o->resource, (m->scale + 119) / 120);
  if (version >= 4) {
    wl_output_send_name(o->resource, m->name);
    wl_output_send_description(o->resource, m->name);
  }
  if (version >= 2) wl_output_send_done(o->resource);
  struct surface *s;
  wl_list_for_each(s, &m->server->input.surfaces, input_link)
    if (s->layer && s->entered_output == m && wl_resource_get_client(s->resource) == client)
      wl_surface_send_enter(s->resource, o->resource);
}
static bool outputs_init(struct server *server) {
  for (unsigned i = 0; i < server->monitor_count; i++)
    if (!wl_global_create(server->display, &wl_output_interface, 4,
                          &server->monitors[i], bind_output)) return false;
  return true;
}
