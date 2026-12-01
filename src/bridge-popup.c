/* xdg-shell v3 popup roles. Shared allocation/transport lives in helper core;
 * positioning is a pure, separately compiled module. No timers or host IPC. */
static const struct xdg_popup_interface popup_impl;
static const struct xdg_surface_interface xdg_surface_impl;
static const struct xdg_positioner_interface positioner_impl;
static struct surface *popup_root(struct surface *s) {
  for (unsigned depth = 0; s && s->popup && s->popup->parent && depth < 64; depth++)
    s = s->popup->parent;
  return s;
}
static bool popup_descendant(struct surface *s, struct surface *parent) {
  for (unsigned depth = 0; s && depth < 64; depth++) {
    if (s == parent) return true;
    s = s->popup ? s->popup->parent : NULL;
  }
  return false;
}
static void popup_forget(struct surface *s) {
  struct input *in = &s->server->input;
  for (unsigned i = 0; i < 64; i++)
    if (in->presses[i].surface == s) in->presses[i].surface = NULL;
}
static void popup_press(struct surface *s, uint32_t serial) {
  struct input *in = &s->server->input;
  struct timespec now; clock_gettime(CLOCK_MONOTONIC, &now);
  unsigned at = in->next_press++ % 64;
  in->presses[at].surface = s;
  in->presses[at].serial = serial;
  in->presses[at].time = (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
  in->presses[at].used = false;
}
static unsigned popup_ordered(struct server *server, struct surface **items) {
  unsigned count = 0; struct surface *s;
  wl_list_for_each(s, &server->input.surfaces, input_link) {
    if (!s->popup || !s->popup->resource || s->popup->done) continue;
    unsigned at = count++;
    while (at && items[at - 1]->popup->order > s->popup->order) {items[at] = items[at - 1]; at--;}
    items[at] = s;
  }
  return count;
}
static void popup_publish(struct server *server) {
  struct input *in = &server->input;
  struct surface *items[64], *top = NULL;
  unsigned n = popup_ordered(server, items);
  for (unsigned i = 0; i < n; i++) if (items[i]->mapped && items[i]->popup->grabbed) top = items[i];
  in->menu_top = top;
  uint32_t state[66] = {0}; unsigned count = 0;
  if (top) {
    struct surface *root = popup_root(top);
    state[0] = top->id; state[1] = root->id;
    if (root->mapped) state[2 + count++] = root->id;
    for (unsigned i = 0; i < n; i++) if (items[i]->mapped && popup_root(items[i]) == root)
      state[2 + count++] = items[i]->id;
  }
  if (!memcmp(state, in->menu_state, sizeof state)) return;
  memcpy(in->menu_state, state, sizeof state);
  uint8_t h[40] = {'L','S','B','2'}, payload[256];
  put32(h + 4, state[0]); put32(h + 8, state[1]); put32(h + 36, LSB_POPUP_GRAB);
  for (unsigned i = 0; i < count; i++) put32(payload + i * 4, state[i + 2]);
  queue_record(server, h, payload, count * 4);
}
static void popup_dismiss(struct surface *parent) {
  if (!parent) return;
  struct server *server = parent->server;
  struct surface *items[64]; unsigned n = popup_ordered(server, items);
  while (n) {
    struct surface *s = items[--n];
    struct popup *p = s->popup;
    if (!p || !p->resource || p->done || !popup_descendant(s, parent)) continue;
    p->done = true; p->grabbed = false;
    input_unmap(s);
    render_forget(s);
    s->mapped = false; s->pixel_bytes = 0;
    if (!p->destroying) xdg_popup_send_popup_done(p->resource);
    emit(s, 0, 0, 0, 0, 0, 0, NULL);
  }
  popup_publish(server);
}
static void popup_remove(struct surface *s) {
  popup_dismiss(s);
  struct surface *child;
  wl_list_for_each(child, &s->server->input.surfaces, input_link)
    if (child->popup && child->popup->parent == s) child->popup->parent = NULL;
  struct popup *p = s->popup;
  if (!p) return;
  if (p->resource) wl_resource_set_user_data(p->resource, NULL);
  if (p->xdg) wl_resource_set_user_data(p->xdg, NULL);
  struct popup_configuration *cfg, *tmp;
  wl_list_for_each_safe(cfg, tmp, &p->configurations, link) {
    wl_list_remove(&cfg->link); free(cfg);
  }
  s->popup = NULL;
  free(p);
}
static struct popup_box parent_geometry(struct surface *s) {
  if (s->popup && s->popup->geometry_set) return s->popup->geometry;
  return (struct popup_box){0, 0, s->width, s->height};
}
static bool popup_place(struct surface *s) {
  struct popup *p = s->popup;
  if (!p || !p->parent || p->done) return false;
  struct popup_box parent = parent_geometry(p->parent);
  struct popup_box self = parent_geometry(s);
  s->x = p->parent->x + parent.x + p->current.x - self.x;
  s->y = p->parent->y + parent.y + p->current.y - self.y;
  return true;
}
static bool popup_schedule(struct popup *p, uint32_t token, bool reposition) {
  struct surface *s = p->surface, *parent = p->parent;
  if (!parent || !parent->mapped || p->done) return false;
  if (wl_list_length(&p->configurations) >= 32) {
    wl_client_post_no_memory(wl_resource_get_client(s->resource)); return false;
  }
  struct monitor *output = surface_output(parent);
  struct popup_box pg = parent_geometry(parent), box;
  if (p->rules.x < 0 || p->rules.y < 0 ||
      (int64_t)p->rules.x + p->rules.anchor_width > pg.width ||
      (int64_t)p->rules.y + p->rules.anchor_height > pg.height) {
    wl_resource_post_error(p->base, XDG_WM_BASE_ERROR_INVALID_POSITIONER, "anchor rectangle outside parent geometry");
    return false;
  }
  struct popup_box bounds = {output->x - parent->x - pg.x,
    output->y - parent->y - pg.y, output->width, output->height};
  if (!popup_position(&p->rules, bounds, &box)) {
    wl_resource_post_error(p->base, XDG_WM_BASE_ERROR_INVALID_POSITIONER, "incomplete or excessive positioner");
    return false;
  }
  struct popup_configuration *cfg = calloc(1, sizeof *cfg);
  if (!cfg) { wl_client_post_no_memory(wl_resource_get_client(s->resource)); return false; }
  cfg->box = box; cfg->serial = wl_display_next_serial(s->server->display);
  wl_list_insert(p->configurations.prev, &cfg->link);
  if (reposition) xdg_popup_send_repositioned(p->resource, token);
  xdg_popup_send_configure(p->resource, box.x, box.y, box.width, box.height);
  xdg_surface_send_configure(p->xdg, cfg->serial);
  p->initial = true;
  return true;
}
static void popup_children(struct surface *parent) {
  struct surface *s;
  wl_list_for_each(s, &parent->server->input.surfaces, input_link) {
    struct popup *p = s->popup;
    if (!p || p->parent != parent || p->done || !p->resource) continue;
    if (!parent->mapped) { popup_dismiss(s); continue; }
    s->current.keyboard_mode = parent->current.keyboard_mode;
    s->pending.keyboard_mode = s->current.keyboard_mode;
    if (s->mapped && popup_place(s)) {
      output_enter(s); input_state(s); viewport_publish(s);
      // Parent movement can alter constraints. Schedule only a changed result,
      // and never repeatedly append an identical unacknowledged configure.
      if (p->rules.reactive) {
        struct popup_box pg = parent_geometry(parent), box;
        struct monitor *m = surface_output(parent);
        struct popup_box bounds = {m->x - parent->x - pg.x, m->y - parent->y - pg.y, m->width, m->height};
        struct popup_box previous = p->current;
        if (!wl_list_empty(&p->configurations)) {
          struct popup_configuration *last = wl_container_of(p->configurations.prev, last, link);
          previous = last->box;
        }
        if (popup_position(&p->rules, bounds, &box) && memcmp(&box, &previous, sizeof box))
          popup_schedule(p, 0, false);
      }
      popup_children(s);
    }
  }
}
static bool popup_prepare(struct surface *s) {
  struct popup *p = s->popup;
  if (!p->resource || !p->parent) {
    wl_resource_post_error(p->xdg, XDG_SURFACE_ERROR_NOT_CONSTRUCTED, "popup needs its layer or popup parent");
    return false;
  }
  if (p->done) return false;
  if (!p->parent->mapped) { popup_dismiss(s); return false; }
  if (!p->initial) {
    if (s->attached && s->buffer) {
      wl_resource_post_error(p->xdg, XDG_SURFACE_ERROR_UNCONFIGURED_BUFFER, "buffer before initial configure"); return false;
    }
    popup_schedule(p, 0, false);
  }
  if (s->attached && s->buffer && !p->acked) {
    wl_resource_post_error(p->xdg, XDG_SURFACE_ERROR_UNCONFIGURED_BUFFER, "buffer before configure acknowledgement"); return false;
  }
  if (p->pending_ack) { p->current = p->acknowledged; p->pending_ack = false; }
  p->geometry = p->pending_geometry; p->geometry_set = p->pending_geometry_set;
  s->current.keyboard_mode = s->pending.keyboard_mode = p->parent->current.keyboard_mode;
  return true;
}
static void popup_role_destroy(struct wl_resource *r) {
  struct popup *p = wl_resource_get_user_data(r);
  if (!p) return;
  p->destroying = true;
  popup_dismiss(p->surface);
  p->resource = NULL;
}
static void popup_request_destroy(struct wl_client *client, struct wl_resource *r) {
  struct popup *p = wl_resource_get_user_data(r);
  if (!p) { wl_resource_destroy(r); return; }
  struct surface *s;
  wl_list_for_each(s, &p->surface->server->input.surfaces, input_link)
    if (s != p->surface && s->popup && s->popup->resource && !s->popup->done && (popup_descendant(s, p->surface) ||
        (p->grabbed && s->popup->grabbed && s->popup->order > p->order))) {
      wl_resource_post_error(p->base, XDG_WM_BASE_ERROR_NOT_THE_TOPMOST_POPUP, "destroy nested popups first"); return;
    }
  wl_resource_destroy(r);
}
static void popup_grab(struct wl_client *client, struct wl_resource *r,
                        struct wl_resource *seat, uint32_t serial) {
  struct popup *p = wl_resource_get_user_data(r);
  if (!p) return;
  struct surface *s = p->surface;
  struct input *in = &s->server->input;
  if (s->mapped || p->grabbed) {
    wl_resource_post_error(r, XDG_POPUP_ERROR_INVALID_GRAB, "grab must precede mapping"); return;
  }
  bool valid = p->parent && wl_resource_instance_of(seat, &wl_seat_interface, &seat_impl) &&
    wl_resource_get_user_data(seat) == s->server && wl_resource_get_client(seat) == client &&
    (!in->menu_top || p->parent == in->menu_top);
  struct surface *items[64]; unsigned n = popup_ordered(s->server, items);
  while (n) {
    struct surface *other = items[--n];
    if (other != s && other->popup->grabbed) {if (p->parent != other) valid = false; break;}
  }
  struct timespec now; clock_gettime(CLOCK_MONOTONIC, &now);
  uint64_t ms = (uint64_t)now.tv_sec * 1000 + now.tv_nsec / 1000000;
  unsigned token;
  for (token = 0; token < 64; token++)
    if (!in->presses[token].used && in->presses[token].serial == serial &&
        in->presses[token].surface && p->parent &&
        popup_root(in->presses[token].surface) == popup_root(p->parent) &&
        wl_resource_get_client(in->presses[token].surface->resource) == client &&
        ms - in->presses[token].time <= 5000) break;
  if (!valid || token == 64) { popup_dismiss(s); return; }
  in->presses[token].used = true;
  p->grabbed = true; p->order = ++s->server->next_popup_order;
}
static void popup_reposition(struct wl_client *client, struct wl_resource *r,
                              struct wl_resource *positioner, uint32_t token) {
  struct popup *p = wl_resource_get_user_data(r);
  if (!p || p->done) return;
  if (!wl_resource_instance_of(positioner, &xdg_positioner_interface, &positioner_impl)) return;
  p->rules = *(struct popup_rules *)wl_resource_get_user_data(positioner);
  popup_schedule(p, token, true);
}
static const struct xdg_popup_interface popup_impl = {.destroy = popup_request_destroy,
  .grab = popup_grab, .reposition = popup_reposition};
static void popup_parent(struct wl_client *client, struct wl_resource *layer, struct wl_resource *r) {
  struct surface *parent = wl_resource_get_user_data(layer);
  struct popup *p = wl_resource_instance_of(r, &xdg_popup_interface, &popup_impl) ? wl_resource_get_user_data(r) : NULL;
  if (!parent || !p || p->parent || p->initial || wl_resource_get_client(r) != client) {
    wl_resource_post_error(layer, ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_SURFACE_STATE, "invalid popup parent assignment"); return;
  }
  p->parent = parent;
}
static void xdg_ack(struct wl_client *client, struct wl_resource *r, uint32_t serial) {
  struct popup *p = wl_resource_get_user_data(r);
  if (!p) return;
  struct popup_configuration *cfg, *tmp;
  bool found = false;
  wl_list_for_each(cfg, &p->configurations, link) if (cfg->serial == serial) {
    p->acknowledged = cfg->box; found = true; break;
  }
  if (!found) { wl_resource_post_error(r, XDG_SURFACE_ERROR_INVALID_SERIAL, "unknown configure serial"); return; }
  wl_list_for_each_safe(cfg, tmp, &p->configurations, link) {
    bool last = cfg->serial == serial; wl_list_remove(&cfg->link); free(cfg); if (last) break;
  }
  p->acked = p->pending_ack = true;
}
static void xdg_geometry(struct wl_client *client, struct wl_resource *r,
                          int32_t x, int32_t y, int32_t w, int32_t h) {
  struct popup *p = wl_resource_get_user_data(r);
  if (!p) return;
  if (w < 1 || h < 1 || w > MAX_DIMENSION || h > MAX_DIMENSION || x < -4096 || x > 4096 || y < -4096 || y > 4096) {
    wl_resource_post_error(r, XDG_SURFACE_ERROR_INVALID_SIZE, "invalid window geometry"); return;
  }
  p->pending_geometry = (struct popup_box){x, y, w, h}; p->pending_geometry_set = true;
}
static void xdg_destroy(struct wl_resource *r) {
  struct popup *p = wl_resource_get_user_data(r);
  if (p) { p->xdg = NULL; popup_remove(p->surface); }
}
static void xdg_destroy_request(struct wl_client *client, struct wl_resource *r) {
  struct popup *p = wl_resource_get_user_data(r);
  if (p && p->resource) { wl_resource_post_error(r, XDG_SURFACE_ERROR_DEFUNCT_ROLE_OBJECT, "destroy popup role first"); return; }
  wl_resource_destroy(r);
}
static void xdg_toplevel(struct wl_client *client, struct wl_resource *r, uint32_t id) {
  wl_resource_post_error(r, XDG_SURFACE_ERROR_NOT_CONSTRUCTED, "private display supports layer-parented popups, not ordinary windows");
}
static void xdg_popup_create(struct wl_client *client, struct wl_resource *r, uint32_t id,
                              struct wl_resource *parent, struct wl_resource *positioner) {
  struct popup *p = wl_resource_get_user_data(r);
  if (!p) return;
  if (p->surface->role || p->resource) { wl_resource_post_error(r, XDG_SURFACE_ERROR_ALREADY_CONSTRUCTED, "surface already has a role"); return; }
  if (parent) {
    struct popup *pp = wl_resource_instance_of(parent, &xdg_surface_interface, &xdg_surface_impl) ? wl_resource_get_user_data(parent) : NULL;
    if (!pp || !pp->resource || pp->done || wl_resource_get_client(parent) != client) {
      wl_resource_post_error(p->base, XDG_WM_BASE_ERROR_INVALID_POPUP_PARENT, "invalid parent popup"); return;
    }
    p->parent = pp->surface;
  }
  p->rules = *(struct popup_rules *)wl_resource_get_user_data(positioner);
  if (p->rules.width < 1 || p->rules.height < 1 || p->rules.anchor_width < 1 || p->rules.anchor_height < 1) {
    wl_resource_post_error(p->base, XDG_WM_BASE_ERROR_INVALID_POSITIONER, "incomplete positioner"); return;
  }
  p->resource = wl_resource_create(client, &xdg_popup_interface, wl_resource_get_version(r), id);
  if (!p->resource) { wl_client_post_no_memory(client); return; }
  p->surface->role = true; p->order = ++p->surface->server->next_popup_order;
  wl_resource_set_implementation(p->resource, &popup_impl, p, popup_role_destroy);
}
static const struct xdg_surface_interface xdg_surface_impl = {.destroy = xdg_destroy_request,
  .get_toplevel = xdg_toplevel, .get_popup = xdg_popup_create,
  .set_window_geometry = xdg_geometry, .ack_configure = xdg_ack};
struct positioner_state { struct popup_rules rules; struct server *server; };
static void positioner_destroy(struct wl_resource *r) {
  struct popup_rules *rules = wl_resource_get_user_data(r);
  struct positioner_state *p = wl_container_of(rules, p, rules);
  p->server->positioner_count--; free(p);
}
static void pos_size(struct wl_client *c, struct wl_resource *r, int32_t w, int32_t h) {
  struct popup_rules *p = wl_resource_get_user_data(r);
  if (w < 1 || h < 1 || w > 4096 || h > 4096) { wl_resource_post_error(r, XDG_POSITIONER_ERROR_INVALID_INPUT, "invalid size"); return; }
  p->width = w; p->height = h;
}
static void pos_rect(struct wl_client *c, struct wl_resource *r, int32_t x, int32_t y, int32_t w, int32_t h) {
  struct popup_rules *p = wl_resource_get_user_data(r);
  if (w < 1 || h < 1 || w > 4096 || h > 4096 || x < -4096 || x > 4096 || y < -4096 || y > 4096) {
    wl_resource_post_error(r, XDG_POSITIONER_ERROR_INVALID_INPUT, "invalid anchor rectangle"); return;
  }
  p->x = x; p->y = y; p->anchor_width = w; p->anchor_height = h;
}
static void pos_anchor(struct wl_client *c, struct wl_resource *r, uint32_t value) {
  if (value > 8) { wl_resource_post_error(r, XDG_POSITIONER_ERROR_INVALID_INPUT, "invalid anchor"); return; }
  ((struct popup_rules *)wl_resource_get_user_data(r))->anchor = value;
}
static void pos_gravity(struct wl_client *c, struct wl_resource *r, uint32_t value) {
  if (value > 8) { wl_resource_post_error(r, XDG_POSITIONER_ERROR_INVALID_INPUT, "invalid gravity"); return; }
  ((struct popup_rules *)wl_resource_get_user_data(r))->gravity = value;
}
static void pos_adjust(struct wl_client *c, struct wl_resource *r, uint32_t value) {
  if (value & ~63u) { wl_resource_post_error(r, XDG_POSITIONER_ERROR_INVALID_INPUT, "invalid adjustment"); return; }
  ((struct popup_rules *)wl_resource_get_user_data(r))->adjustment = value;
}
static void pos_offset(struct wl_client *c, struct wl_resource *r, int32_t x, int32_t y) {
  struct popup_rules *p = wl_resource_get_user_data(r);
  if (x < -8192 || x > 8192 || y < -8192 || y > 8192) { wl_resource_post_error(r, XDG_POSITIONER_ERROR_INVALID_INPUT, "excessive offset"); return; }
  p->offset_x = x; p->offset_y = y;
}
static void pos_reactive(struct wl_client *c, struct wl_resource *r) { ((struct popup_rules *)wl_resource_get_user_data(r))->reactive = true; }
static void pos_parent_size(struct wl_client *c, struct wl_resource *r, int32_t w, int32_t h) {
  if (w < 1 || h < 1) { wl_resource_post_error(r, XDG_POSITIONER_ERROR_INVALID_INPUT, "invalid parent size"); return; }
  struct popup_rules *p = wl_resource_get_user_data(r); p->parent_width = w; p->parent_height = h;
}
static void pos_parent_serial(struct wl_client *c, struct wl_resource *r, uint32_t serial) {
  ((struct popup_rules *)wl_resource_get_user_data(r))->parent_serial = serial;
}
static const struct xdg_positioner_interface positioner_impl = {.destroy = destroy_request,
  .set_size = pos_size, .set_anchor_rect = pos_rect, .set_anchor = pos_anchor,
  .set_gravity = pos_gravity, .set_constraint_adjustment = pos_adjust, .set_offset = pos_offset,
  .set_reactive = pos_reactive, .set_parent_size = pos_parent_size, .set_parent_configure = pos_parent_serial};
static void wm_positioner(struct wl_client *c, struct wl_resource *r, uint32_t id) {
  struct server *server = wl_resource_get_user_data(r);
  if (server->positioner_count >= 128) { wl_client_post_no_memory(c); return; }
  struct positioner_state *p = calloc(1, sizeof *p);
  struct wl_resource *resource = p ? wl_resource_create(c, &xdg_positioner_interface, wl_resource_get_version(r), id) : NULL;
  if (!resource) { free(p); wl_client_post_no_memory(c); return; }
  p->server = server; server->positioner_count++;
  wl_resource_set_implementation(resource, &positioner_impl, &p->rules, positioner_destroy);
}
static void wm_surface(struct wl_client *c, struct wl_resource *r, uint32_t id, struct wl_resource *surface) {
  struct surface *s = wl_resource_get_user_data(surface);
  if (!wl_resource_instance_of(surface, &wl_surface_interface, &surface_impl) || s->role || s->popup || s->attached || s->committed) {
    wl_resource_post_error(r, XDG_WM_BASE_ERROR_ROLE, "surface already used"); return;
  }
  struct popup *p = calloc(1, sizeof *p);
  if (!p) { wl_client_post_no_memory(c); return; }
  p->surface = s; p->base = r;
  p->xdg = wl_resource_create(c, &xdg_surface_interface, wl_resource_get_version(r), id);
  if (!p->xdg) { free(p); wl_client_post_no_memory(c); return; }
  wl_list_init(&p->configurations); s->popup = p;
  wl_resource_set_implementation(p->xdg, &xdg_surface_impl, p, xdg_destroy);
}
static void wm_destroy(struct wl_client *c, struct wl_resource *r) {
  struct server *server = wl_resource_get_user_data(r); struct surface *s;
  wl_list_for_each(s, &server->input.surfaces, input_link)
    if (s->popup && s->popup->base == r) {
      wl_resource_post_error(r, XDG_WM_BASE_ERROR_DEFUNCT_SURFACES, "xdg surfaces still live"); return;
    }
  wl_resource_destroy(r);
}
static void wm_pong(struct wl_client *c, struct wl_resource *r, uint32_t serial) {}
static const struct xdg_wm_base_interface wm_impl = {.destroy = wm_destroy,
  .create_positioner = wm_positioner, .get_xdg_surface = wm_surface, .pong = wm_pong};
static void wm_bind(struct wl_client *c, void *server, uint32_t version, uint32_t id) {
  struct wl_resource *r = wl_resource_create(c, &xdg_wm_base_interface, version, id);
  if (!r) { wl_client_post_no_memory(c); return; }
  wl_resource_set_implementation(r, &wm_impl, server, NULL);
}
static bool popup_init(struct server *server) {
  return !server->input.enabled || wl_global_create(server->display, &xdg_wm_base_interface, 3, server, wm_bind);
}
