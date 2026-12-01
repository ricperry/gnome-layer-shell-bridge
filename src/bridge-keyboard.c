/* Included by bridge-helper.c. Native keymap I/O lives in host-keymap.c. */
static uint32_t get32(const uint8_t *p);
static bool keyboard_client(struct keyboard *k, struct surface *s) {
  return s && wl_resource_get_client(k->resource) == wl_resource_get_client(s->resource);
}
static bool has_keyboard(struct surface *s) {
  struct keyboard *k;
  wl_list_for_each(k, &s->server->input.keyboards, link)
    if (keyboard_client(k, s)) return true;
  return false;
}
static void keyboard_publish(struct surface *s) {
  struct input *in = &s->server->input;
  if (!in->enabled || !surface_overlay(s)) return;
  bool eligible = s->mapped && s->current.keyboard_mode == 2 && has_keyboard(s) && in->keymap;
  if (s->keyboard_published && s->keyboard_eligible == eligible &&
      s->published_keyboard_mode == s->current.keyboard_mode &&
      s->published_keymap_generation == in->keymap_generation) return;
  uint8_t h[40] = {'L','S','B','2'};
  char names[4096]; uint32_t size = 0;
  unsigned layouts = in->keymap ? xkb_keymap_num_layouts(in->keymap) : 0;
  for (unsigned i = 0; i < layouts; i++) {
    const char *name = xkb_keymap_layout_get_name(in->keymap, i);
    if (!name) name = "";
    size_t length = strlen(name) + 1;
    if (size + length > sizeof names) { eligible = false; size = 0; layouts = 0; break; }
    memcpy(names + size, name, length); size += length;
  }
  put32(h + 4, s->id); put32(h + 16, in->keymap_generation);
  put32(h + 20, layouts);
  put32(h + 24, s->current.keyboard_mode); put32(h + 28, eligible);
  put32(h + 36, 6); queue_record(s->server, h, (uint8_t *)names, size);
  s->keyboard_published = true; s->keyboard_eligible = eligible;
  s->published_keyboard_mode = s->current.keyboard_mode;
  s->published_keymap_generation = in->keymap_generation;
  if (!eligible && in->keyboard_focus == s) keyboard_focus(s->server, NULL);
}
static uint32_t keyboard_time(void) {
  struct timespec t; clock_gettime(CLOCK_MONOTONIC, &t);
  return (uint32_t)((uint64_t)t.tv_sec * 1000 + t.tv_nsec / 1000000);
}
static void keyboard_focus(struct server *server, struct surface *next) {
  struct input *in = &server->input;
  if (in->keyboard_focus == next) return;
  struct keyboard *k;
  uint32_t serial = wl_display_next_serial(server->display), time = keyboard_time();
  wl_list_for_each(k, &in->keyboards, link) {
    if (keyboard_client(k, in->keyboard_focus)) {
      for (unsigned i = 0; i < in->key_count; i++)
        wl_keyboard_send_key(k->resource, serial, time, in->keys[i], WL_KEYBOARD_KEY_STATE_RELEASED);
      wl_keyboard_send_modifiers(k->resource, serial, 0, 0, 0, 0);
      wl_keyboard_send_leave(k->resource, serial, in->keyboard_focus->resource);
    }
  }
  in->key_count = 0; in->keyboard_focus = next;
  memset(in->modifiers, 0, sizeof in->modifiers);
  struct wl_array keys; wl_array_init(&keys);
  wl_list_for_each(k, &in->keyboards, link)
    if (keyboard_client(k, next)) {
      wl_keyboard_send_enter(k->resource, serial, next->resource, &keys);
      wl_keyboard_send_modifiers(k->resource, serial, 0, 0, 0, 0);
    }
  wl_array_release(&keys);
  text_focus(server, next);
}
static void keyboard_map(struct keyboard *k) {
  struct input *in = &k->server->input;
  if (!in->keymap) return;
  wl_keyboard_send_keymap(k->resource, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, in->keymap_fd, in->keymap_size);
  if (wl_resource_get_version(k->resource) >= 4)
    wl_keyboard_send_repeat_info(k->resource, in->repeat_rate, in->repeat_delay);
}
static void keyboard_host_changed(void *data, int fd, uint32_t size, int32_t rate, int32_t delay) {
  struct server *server = data; struct input *in = &server->input;
  void *bytes = mmap(NULL, size, PROT_READ, MAP_PRIVATE, fd, 0);
  if (bytes == MAP_FAILED) { in->host_invalid = true; return; }
  struct xkb_context *context = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
  struct xkb_keymap *map = context && ((char *)bytes)[size - 1] == 0 ?
    xkb_keymap_new_from_string(context, bytes, XKB_KEYMAP_FORMAT_TEXT_V1, XKB_KEYMAP_COMPILE_NO_FLAGS) : NULL;
  munmap(bytes, size); if (context) xkb_context_unref(context);
  int copy = map ? fcntl(fd, F_DUPFD_CLOEXEC, 3) : -1;
  if (copy < 0) { if (map) xkb_keymap_unref(map); in->host_invalid = true; return; }
  keyboard_focus(server, NULL);
  if (in->keymap) xkb_keymap_unref(in->keymap);
  if (in->keymap_fd >= 0) close(in->keymap_fd);
  in->keymap = map; in->keymap_fd = copy; in->keymap_size = size;
  in->repeat_rate = rate; in->repeat_delay = delay; in->keymap_generation++;
  struct keyboard *k; wl_list_for_each(k, &in->keyboards, link) keyboard_map(k);
  struct surface *s; wl_list_for_each(s, &in->surfaces, input_link) {
    s->published = false; input_state(s);
  }
}
static void keyboard_close_host(struct server *server) {
  struct input *in = &server->input;
  keyboard_focus(server, NULL);
  if (in->host_source) wl_event_source_remove(in->host_source);
  in->host_source = NULL;
  host_keymap_close(in->host); in->host = NULL;
  if (in->keymap) xkb_keymap_unref(in->keymap);
  in->keymap = NULL;
  if (in->keymap_fd >= 0) close(in->keymap_fd);
  in->keymap_fd = -1;
}
static int keyboard_host_ready(int fd, uint32_t mask, void *data) {
  struct server *server = data; struct input *in = &server->input;
  int status = mask & (WL_EVENT_ERROR | WL_EVENT_HANGUP) ? -1 :
    host_keymap_dispatch(in->host, !!(mask & WL_EVENT_READABLE));
  if (in->host_invalid) { status = -1; in->host_invalid = false; }
  if (status < 0) {
    keyboard_close_host(server);
    struct surface *s; wl_list_for_each(s, &in->surfaces, input_link) keyboard_publish(s);
  } else wl_event_source_fd_update(in->host_source, WL_EVENT_READABLE | (status ? WL_EVENT_WRITABLE : 0));
  return 0;
}
static void keyboard_destroy(struct wl_resource *resource) {
  struct keyboard *k = wl_resource_get_user_data(resource); struct server *server = k->server;
  wl_list_remove(&k->link); free(k);
  if (wl_list_empty(&server->input.keyboards)) keyboard_close_host(server);
  struct surface *s; wl_list_for_each(s, &server->input.surfaces, input_link) keyboard_publish(s);
}
static const struct wl_keyboard_interface keyboard_impl = {.release = destroy_request};
static void seat_keyboard(struct wl_client *client, struct wl_resource *seat, uint32_t id) {
  struct server *server = wl_resource_get_user_data(seat); struct input *in = &server->input;
  if (!in->host_display) {
    wl_resource_post_error(seat, WL_SEAT_ERROR_MISSING_CAPABILITY, "native keyboard source unavailable"); return;
  }
  if (wl_list_length(&in->keyboards) >= 64) { wl_client_post_no_memory(client); return; }
  struct keyboard *k = calloc(1, sizeof *k); if (!k) { wl_client_post_no_memory(client); return; }
  k->server = server; k->resource = wl_resource_create(client, &wl_keyboard_interface, wl_resource_get_version(seat), id);
  if (!k->resource) { free(k); wl_client_post_no_memory(client); return; }
  wl_list_insert(in->keyboards.prev, &k->link);
  wl_resource_set_implementation(k->resource, &keyboard_impl, k, keyboard_destroy);
  if (!in->host && in->host_display) {
    in->host = host_keymap_open(in->host_display, keyboard_host_changed, server);
    if (in->host) in->host_source = wl_event_loop_add_fd(wl_display_get_event_loop(server->display),
        host_keymap_fd(in->host), WL_EVENT_READABLE, keyboard_host_ready, server);
    if (in->host && !in->host_source) keyboard_close_host(server);
  }
  keyboard_map(k);
  if (keyboard_client(k, in->keyboard_focus)) {
    struct wl_array keys; wl_array_init(&keys);
    if (in->key_count) {
      void *data = wl_array_add(&keys, in->key_count * sizeof(uint32_t));
      if (data) memcpy(data, in->keys, in->key_count * sizeof(uint32_t));
    }
    uint32_t serial = wl_display_next_serial(server->display);
    wl_keyboard_send_enter(k->resource, serial, in->keyboard_focus->resource, &keys);
    wl_keyboard_send_modifiers(k->resource, serial, in->modifiers[0], in->modifiers[1], in->modifiers[2], in->modifiers[3]);
    wl_array_release(&keys);
  }
  struct surface *s; wl_list_for_each(s, &in->surfaces, input_link) keyboard_publish(s);
}
static xkb_mod_mask_t keyboard_mask(struct xkb_keymap *map, uint32_t clutter) {
  static const char *names[] = {"Shift", "Lock", "Control", "Mod1", "Mod2", "Mod3", "Mod4", "Mod5"};
  xkb_mod_mask_t mask = 0;
  for (unsigned i = 0; i < 8; i++) {
    xkb_mod_index_t index = xkb_keymap_mod_get_index(map, names[i]);
    if ((clutter & (1u << i)) && index != XKB_MOD_INVALID && index < 32) mask |= 1u << index;
  }
  return mask;
}
static void keyboard_command(struct server *server, struct surface *s, const uint8_t *b) {
  struct input *in = &server->input; uint32_t type = get32(b + 4);
  if (type == 9) {
    if (!get32(b + 8)) { keyboard_focus(server, NULL); return; }
    if (in->menu_top && in->menu_top->keyboard_eligible && s != in->menu_top) return;
    if (s && s->revision == get32(b + 12) && s->keyboard_eligible &&
        get32(b + 28) == in->keymap_generation) keyboard_focus(server, s);
    return;
  }
  if (!s || in->keyboard_focus != s || !in->keymap) return;
  /* A release belongs to its delivered down even after a region/geometry commit.
   * Modifier cleanup has the same focus/identity lifetime, not region lifetime. */
  if (s->revision != get32(b + 12) && type != LSI_MODIFIERS &&
      !(type == LSI_KEY && get32(b + 32) == 0)) return;
  if (in->menu_top && in->menu_top->keyboard_eligible && s != in->menu_top) return;
  uint32_t serial = wl_display_next_serial(server->display);
  uint32_t detail = get32(b + 28), value = get32(b + 32);
  if (type == 10) {
    if (detail > 767 || value > 1) return;
    unsigned at = 0; while (at < in->key_count && in->keys[at] != detail) at++;
    if ((value && at < in->key_count) || (!value && at == in->key_count)) return;
    if (value) { if (in->key_count == 256) return; in->keys[in->key_count++] = detail; }
    else in->keys[at] = in->keys[--in->key_count];
  } else if (type == 11) {
    if (get32(b + 16) >= xkb_keymap_num_layouts(in->keymap)) return;
    in->modifiers[0] = keyboard_mask(in->keymap, detail);
    in->modifiers[1] = keyboard_mask(in->keymap, value);
    in->modifiers[2] = keyboard_mask(in->keymap, get32(b + 36));
    in->modifiers[3] = get32(b + 16);
  }
  struct keyboard *k; wl_list_for_each(k, &in->keyboards, link) {
    if (!keyboard_client(k, s)) continue;
    if (type == 10) wl_keyboard_send_key(k->resource, serial, get32(b + 16), detail, value);
    else if (type == 11 && get32(b + 16) < xkb_keymap_num_layouts(in->keymap))
      wl_keyboard_send_modifiers(k->resource, serial, in->modifiers[0], in->modifiers[1], in->modifiers[2], in->modifiers[3]);
  }
}
