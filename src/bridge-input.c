/* Pointer-only seat for the interactive private display. No polling/timers. */
static uint32_t get32(const uint8_t *p) {
  return (uint32_t)p[0] | (uint32_t)p[1] << 8 | (uint32_t)p[2] << 16 |
         (uint32_t)p[3] << 24;
}
static bool same_client(struct pointer *p, struct surface *s) {
  return s && wl_resource_get_client(p->resource) ==
                  wl_resource_get_client(s->resource);
}
static bool has_pointer(struct surface *s) {
  struct pointer *p;
  wl_list_for_each(p, &s->server->input.pointers, link)
    if (same_client(p, s))
      return true;
  return false;
}
static void cursor_control(struct server *server, uint32_t mode) {
  if (!server->input.enabled)
    return;
  uint8_t h[40] = {'L', 'S', 'B', '2'};
  put32(h + 4, server->input.cursor ? server->input.cursor->id : 0);
  put32(h + 8, server->input.hotspot_x);
  put32(h + 12, server->input.hotspot_y);
  put32(h + 16, mode); /* 0 host default, 1 hidden, 2 custom surface */
  put32(h + 36, 4);
  queue_record(server, h, NULL, 0);
}
static void input_cursor_pixels(struct surface *s, int w, int h, int lw,
                                int lh, const uint8_t *pixels) {
  if (!s->server->input.enabled)
    return;
  uint8_t header[40] = {'L', 'S', 'B', '2'};
  put32(header + 4, s->id);
  put32(header + 16, w);
  put32(header + 20, h);
  put32(header + 24, lw);
  put32(header + 28, lh);
  put32(header + 36, 3);
  queue_record(s->server, header, pixels, pixels ? (uint32_t)w * h * 4 : 0);
}
static void input_focus(struct server *server, struct surface *surface,
                         wl_fixed_t x, wl_fixed_t y) {
  struct input *in = &server->input;
  in->focus_x = x;
  in->focus_y = y;
  if (in->focus == surface)
    return;
  struct pointer *p;
  uint32_t serial = wl_display_next_serial(server->display);
  wl_list_for_each(p, &in->pointers, link) {
    if (same_client(p, in->focus)) {
      wl_pointer_send_leave(p->resource, serial, in->focus->resource);
      p->enter_serial = 0;
      if (wl_resource_get_version(p->resource) >= 5)
        wl_pointer_send_frame(p->resource);
    }
  }
  in->focus = surface;
  in->cursor = NULL;
  cursor_control(server, 0);
  wl_list_for_each(p, &in->pointers, link) {
    if (same_client(p, surface)) {
      p->enter_serial = wl_display_next_serial(server->display);
      wl_pointer_send_enter(p->resource, p->enter_serial, surface->resource, x, y);
      if (wl_resource_get_version(p->resource) >= 5)
        wl_pointer_send_frame(p->resource);
    }
  }
}
static void input_state(struct surface *s) {
  keyboard_publish(s);
  if (!s->server->input.enabled || !surface_overlay(s))
    return;
  bool eligible = s->mapped && has_pointer(s);
  if (s->published && s->published_eligible == eligible &&
      s->published_infinite == s->current_infinite &&
      s->published_x == s->x && s->published_y == s->y &&
      s->published_width == s->width && s->published_height == s->height &&
      (s->current_infinite || pixman_region32_equal(&s->published_input, &s->current_input))) {
    touch_publish(s); return;
  }
  uint8_t header[40] = {'L', 'S', 'B', '2'};
  int count = 0;
  pixman_box32_t *rects = pixman_region32_rectangles(&s->current_input, &count);
  uint32_t length = 16 + (uint32_t)count * 16;
  uint8_t *payload = calloc(1, length);
  if (!payload) {
    wl_display_terminate(s->server->display);
    return;
  }
  put32(header + 4, s->id);
  put32(header + 8, s->x);
  put32(header + 12, s->y);
  put32(header + 24, s->width);
  put32(header + 28, s->height);
  put32(header + 36, 2);
  put32(payload, ++s->revision);
  put32(payload + 4, eligible);
  put32(payload + 8, s->current_infinite);
  put32(payload + 12, count);
  for (int i = 0; i < count; i++) {
    put32(payload + 16 + i * 16, rects[i].x1);
    put32(payload + 20 + i * 16, rects[i].y1);
    put32(payload + 24 + i * 16, rects[i].x2 - rects[i].x1);
    put32(payload + 28 + i * 16, rects[i].y2 - rects[i].y1);
  }
  queue_record(s->server, header, payload, length);
  free(payload);
  touch_publish(s);
  s->published = true;
  s->published_eligible = eligible;
  s->published_infinite = s->current_infinite;
  s->published_x = s->x;
  s->published_y = s->y;
  s->published_width = s->width;
  s->published_height = s->height;
  pixman_region32_copy(&s->published_input, &s->current_input);
  if ((!s->mapped || !has_pointer(s)) && s->server->input.focus == s) {
    s->server->input.grab = NULL;
    s->server->input.button_count = 0;
    input_focus(s->server, NULL, 0, 0);
  }
}
static void input_commit(struct surface *s) {
  s->current_infinite = s->pending_infinite;
  pixman_region32_copy(&s->current_input, &s->pending_input);
  if (s->mapped && surface_overlay(s) && !place_surface(s))
    return;
  input_state(s);
}
static void input_unmap(struct surface *s) {
  popup_forget(s);
  touch_cancel_surface(s);
  s->touch_published = false;
  if (s->server->input.keyboard_focus == s) keyboard_focus(s->server, NULL);
  s->keyboard_published = false;
  struct input *in = &s->server->input;
  if (in->grab == s) {
    in->grab = NULL;
    in->button_count = 0;
  }
  if (in->focus == s)
    input_focus(s->server, NULL, 0, 0);
  if (in->cursor == s) {
    in->cursor = NULL;
    cursor_control(s->server, 0);
  }
}
static void input_destroy(struct surface *s) {
  input_unmap(s);
  wl_list_remove(&s->input_link);
  pixman_region32_fini(&s->pending_input);
  pixman_region32_fini(&s->current_input);
  pixman_region32_fini(&s->published_input);
}
static void pointer_destroy(struct wl_resource *resource) {
  struct pointer *p = wl_resource_get_user_data(resource);
  struct server *server = p->server;
  struct wl_client *client = wl_resource_get_client(resource);
  wl_list_remove(&p->link);
  free(p);
  struct surface *s;
  wl_list_for_each(s, &server->input.surfaces, input_link)
    if (wl_resource_get_client(s->resource) == client)
      input_state(s);
}
static void pointer_cursor(struct wl_client *client, struct wl_resource *resource,
                            uint32_t serial, struct wl_resource *cursor,
                            int32_t x, int32_t y) {
  struct pointer *p = wl_resource_get_user_data(resource);
  struct input *in = &p->server->input;
  if (!same_client(p, in->focus) || !serial || serial != p->enter_serial)
    return;
  struct surface *s = cursor ? wl_resource_get_user_data(cursor) : NULL;
  if (s && s->role && !s->cursor_role) {
    wl_resource_post_error(resource, WL_POINTER_ERROR_ROLE, "surface has another role");
    return;
  }
  if (s) {
    s->role = s->cursor_role = true;
    /* Cursor input is always empty, regardless of set_input_region requests. */
  }
  in->cursor = s;
  in->hotspot_x = x;
  in->hotspot_y = y;
  cursor_control(p->server, s ? 2 : 1);
}
static const struct wl_pointer_interface pointer_impl = {
    .set_cursor = pointer_cursor, .release = destroy_request};
static void seat_pointer(struct wl_client *client, struct wl_resource *seat,
                          uint32_t id) {
  struct server *server = wl_resource_get_user_data(seat);
  if (wl_list_length(&server->input.pointers) >= 128) {
    wl_client_post_no_memory(client);
    return;
  }
  struct pointer *p = calloc(1, sizeof *p);
  if (!p) { wl_client_post_no_memory(client); return; }
  p->server = server;
  p->resource = wl_resource_create(client, &wl_pointer_interface,
                                   wl_resource_get_version(seat), id);
  if (!p->resource) { free(p); wl_client_post_no_memory(client); return; }
  wl_list_insert(server->input.pointers.prev, &p->link);
  wl_resource_set_implementation(p->resource, &pointer_impl, p, pointer_destroy);
  if (same_client(p, server->input.focus)) {
    p->enter_serial = wl_display_next_serial(server->display);
    wl_pointer_send_enter(p->resource, p->enter_serial, server->input.focus->resource,
                          server->input.focus_x, server->input.focus_y);
    if (wl_resource_get_version(p->resource) >= 5)
      wl_pointer_send_frame(p->resource);
  }
  struct surface *s;
  wl_list_for_each(s, &server->input.surfaces, input_link)
    if (wl_resource_get_client(s->resource) == client)
      input_state(s);
}
static const struct wl_seat_interface seat_impl = {
    .get_pointer = seat_pointer, .get_keyboard = seat_keyboard,
    .get_touch = seat_touch, .release = destroy_request};
static void bind_seat(struct wl_client *client, void *data, uint32_t version,
                       uint32_t id) {
  struct wl_resource *r = wl_resource_create(client, &wl_seat_interface, version, id);
  if (!r) { wl_client_post_no_memory(client); return; }
  wl_resource_set_implementation(r, &seat_impl, data, NULL);
  if (version >= 2) wl_seat_send_name(r, "bridge-pointer");
  wl_seat_send_capabilities(r, WL_SEAT_CAPABILITY_POINTER | WL_SEAT_CAPABILITY_TOUCH |
      ( ((struct server *)data)->input.host_display ? WL_SEAT_CAPABILITY_KEYBOARD : 0));
}
static bool accepts(struct surface *s, wl_fixed_t x, wl_fixed_t y) {
  double dx = wl_fixed_to_double(x), dy = wl_fixed_to_double(y);
  return s->mapped && surface_overlay(s) && has_pointer(s) && dx >= 0 && dy >= 0 &&
         dx < s->width && dy < s->height &&
         (s->current_infinite || pixman_region32_contains_point(
             &s->current_input, wl_fixed_to_int(x), wl_fixed_to_int(y), NULL));
}
static void input_command(struct server *server, const uint8_t *b) {
  struct input *in = &server->input;
  uint32_t type = get32(b + 4), id = get32(b + 8), rev = get32(b + 12);
  if (type == LSI_PAINT) { paint_ack(record_surface(server, id), get32(b + 28), get32(b + 16)); return; }
  if (type == LSI_OUTPUT) { output_select(server, get32(b + 28)); return; }
  uint32_t time = get32(b + 16), detail = get32(b + 28), value = get32(b + 32);
  wl_fixed_t x = (int32_t)get32(b + 20), y = (int32_t)get32(b + 24);
  struct surface *s = NULL, *candidate;
  wl_list_for_each(candidate, &in->surfaces, input_link)
    if (candidate->id == id) { s = candidate; break; }
  if (type == LSI_POPUP_DISMISS) {
    if (s && in->menu_top == s && s->revision == rev) popup_dismiss(popup_root(s));
    return;
  }
  if (type >= LSI_TOUCH_DOWN && type <= LSI_TOUCH_CANCEL) {touch_command(server, s, b); return;}
  if (type >= LSI_KEYBOARD_FOCUS && type <= LSI_MODIFIERS) { keyboard_command(server, s, b); return; }
  if (type < 1 || type > 4)
    return;
  if (in->grab) {
    /* A queued event for another surface must never escape an implicit grab. */
    if (s != in->grab)
      return;
    s = in->grab;
  } else if (id && (!s || s->revision != rev || !accepts(s, x, y))) {
    return;
  }
  if (in->menu_top && s && popup_root(s) != popup_root(in->menu_top)) return;
  if ((type == 1 || type == 4) && !in->grab)
    input_focus(server, s, x, y);
  if (!s || in->focus != s)
    return;
  in->focus_x = x;
  in->focus_y = y;
  if (type == 4)
    return;
  if (type == 2) {
    if (detail < 0x110 || detail > 0x11f || value > 1)
      return;
    unsigned at = 0;
    while (at < in->button_count && in->buttons[at] != detail) at++;
    if ((value && at < in->button_count) || (!value && at == in->button_count))
      return;
    if (value) {
      if (in->button_count == 32) return;
      in->buttons[in->button_count++] = detail;
      in->grab = s;
    } else {
      in->buttons[at] = in->buttons[--in->button_count];
    }
  }
  uint32_t serial = type == 2 ? wl_display_next_serial(server->display) : 0;
  if (type == LSI_BUTTON && value) popup_press(s, serial);
  struct pointer *p;
  wl_list_for_each(p, &in->pointers, link) {
    if (!same_client(p, s)) continue;
    int version = wl_resource_get_version(p->resource);
    if (type == 1)
      wl_pointer_send_motion(p->resource, time, x, y);
    else if (type == 2)
      wl_pointer_send_button(p->resource, serial, time, detail, value);
    else if (detail <= 1) {
      uint32_t source = get32(b + 36);
      if ((source & 255) > 3) continue;
      if (version >= 5) wl_pointer_send_axis_source(p->resource, source & 255);
      if ((int32_t)value) {
        wl_pointer_send_axis(p->resource, time, detail, (int32_t)value);
        if (version >= 5 && (source & 255) == WL_POINTER_AXIS_SOURCE_WHEEL)
          wl_pointer_send_axis_discrete(p->resource, detail, (int32_t)value > 0 ? 1 : -1);
      }
      if (version >= 5 && (source & 256)) wl_pointer_send_axis_stop(p->resource, time, detail);
    }
    if (version >= 5) wl_pointer_send_frame(p->resource);
  }
  if (type == 2 && !in->button_count)
    in->grab = NULL;
}
static int input_ready(int fd, uint32_t mask, void *data) {
  struct server *server = data;
  struct input *in = &server->input;
  /* Limit work per event-loop dispatch; pipe readiness schedules the remainder. */
  for (unsigned commands = 0; commands < 256; commands++) {
    if (in->text_expected) {
      ssize_t n = read(fd, in->text_command + in->text_length, in->text_expected - in->text_length);
      if (n < 0 && errno == EINTR) continue;
      if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) return 0;
      if (n <= 0) {wl_display_terminate(server->display); return 0;}
      in->text_length += n;
      if (in->text_length == in->text_expected) {
        text_command(server, in->command, in->text_command, in->text_length);
        in->text_expected = in->text_length = in->command_length = 0;
      }
      continue;
    }
    ssize_t n = read(fd, in->command + in->command_length, 40 - in->command_length);
    if (n < 0 && errno == EINTR) continue;
    if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK)) return 0;
    if (n <= 0) {wl_display_terminate(server->display); return 0;}
    in->command_length += n;
    if (in->command_length == 40) {
      if (memcmp(in->command, "LSI2", 4)) {wl_display_terminate(server->display); return 0;}
      if (get32(in->command + 4) == LSI_TEXT) {
        in->text_expected = get32(in->command + 36);
        if (in->text_expected < 12 || in->text_expected > sizeof in->text_command) {
          wl_display_terminate(server->display); return 0;
        }
      } else {input_command(server, in->command); in->command_length = 0;}
    }
  }
  return 0;
}
static bool input_init(struct server *s) {
  if (!s->input.enabled) return true;
  int flags = fcntl(STDIN_FILENO, F_GETFL);
  if (flags < 0 || fcntl(STDIN_FILENO, F_SETFL, flags | O_NONBLOCK) < 0)
    return false;
  s->input.source = wl_event_loop_add_fd(wl_display_get_event_loop(s->display),
      STDIN_FILENO, WL_EVENT_READABLE, input_ready, s);
  return s->input.source && wl_global_create(s->display, &wl_seat_interface, 5, s, bind_seat);
}
