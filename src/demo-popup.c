/* Included after demo-pointer.h: menu owns its Wayland roles and one image. */
static void demo_menu_close(struct demo_pointer *p) {
  struct demo_menu *m = &p->menu;
  if (!m->popup) return;
  if (m->viewport) wp_viewport_destroy(m->viewport);
  xdg_popup_destroy(m->popup);
  xdg_surface_destroy(m->xdg);
  wl_surface_destroy(m->surface);
  if (p->entered == m->surface) p->entered = NULL;
  m->surface = NULL; m->popup = NULL; m->xdg = NULL; m->viewport = NULL;
  m->opened = m->pressed = false;
  puts("POPUP_DONE"); fflush(stdout);
}
static void demo_popup_configure(void *data, struct xdg_popup *popup,
                                  int32_t x, int32_t y, int32_t w, int32_t h) {
  struct demo_menu *m = data; m->width = w; m->height = h; m->x = x; m->y = y;
  printf("POPUP_CONFIGURE %d %d %d %d\n", x, y, w, h); fflush(stdout);
}
static void demo_popup_done(void *data, struct xdg_popup *popup) {
  demo_menu_close(((struct demo_menu *)data)->owner);
}
static void demo_popup_repositioned(void *data, struct xdg_popup *popup, uint32_t token) {}
static const struct xdg_popup_listener demo_popup_listener = {.configure = demo_popup_configure,
  .popup_done = demo_popup_done, .repositioned = demo_popup_repositioned};
static void demo_xdg_configure(void *data, struct xdg_surface *xdg, uint32_t serial) {
  struct demo_menu *m = data;
  xdg_surface_ack_configure(xdg, serial);
  unsigned scale = m->scale120 ? m->scale120 : 120;
  int w = (m->width * scale + 60) / 120, h = (m->height * scale + 60) / 120;
  if (!m->viewport) { w = m->width; h = m->height; }
  if (w < 1 || h < 1 || w > 4096 || h > 4096) { demo_menu_close(m->owner); return; }
  int fd = memfd_create("bridge-menu", MFD_CLOEXEC);
  size_t bytes = (size_t)w * h * 4;
  if (fd < 0 || ftruncate(fd, bytes) < 0) { if (fd >= 0) close(fd); demo_menu_close(m->owner); return; }
  uint8_t *pixels = mmap(NULL, bytes, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
  if (pixels == MAP_FAILED) { close(fd); demo_menu_close(m->owner); return; }
  cairo_surface_t *image = cairo_image_surface_create_for_data(pixels, CAIRO_FORMAT_ARGB32, w, h, w * 4);
  cairo_surface_set_device_scale(image, (double)w / m->width, (double)h / m->height);
  cairo_t *cr = cairo_create(image);
  cairo_set_source_rgb(cr, .075, .10, .15); cairo_paint(cr);
  cairo_set_source_rgb(cr, .30, .37, .48); cairo_set_line_width(cr, 1);
  cairo_rectangle(cr, .5, .5, m->width - 1, m->height - 1); cairo_stroke(cr);
  cairo_move_to(cr, 1, m->height / 2); cairo_line_to(cr, m->width - 1, m->height / 2); cairo_stroke(cr);
  cairo_select_font_face(cr, "sans-serif", CAIRO_FONT_SLANT_NORMAL, CAIRO_FONT_WEIGHT_NORMAL);
  cairo_set_font_size(cr, 18); cairo_set_source_rgb(cr, 1, 1, 1);
  cairo_move_to(cr, 16, m->height / 4 + 6); cairo_show_text(cr, m->owner->muted ? "Unmute" : "Mute");
  cairo_move_to(cr, 16, m->height * 3 / 4 + 6); cairo_show_text(cr, "Close menu");
  cairo_destroy(cr); cairo_surface_flush(image); cairo_surface_destroy(image);
  struct wl_shm_pool *pool = wl_shm_create_pool(m->shm, fd, bytes);
  struct wl_buffer *buffer = wl_shm_pool_create_buffer(pool, 0, w, h, w * 4, WL_SHM_FORMAT_ARGB8888);
  wl_shm_pool_destroy(pool);
  if (m->viewport) wp_viewport_set_destination(m->viewport, m->width, m->height);
  wl_surface_attach(m->surface, buffer, 0, 0);
  wl_surface_damage(m->surface, 0, 0, m->width, m->height);
  wl_surface_commit(m->surface);
  wl_buffer_destroy(buffer); munmap(pixels, bytes); close(fd);
  if (!m->opened) { puts("POPUP_OPEN"); fflush(stdout); m->opened = true; }
}
static const struct xdg_surface_listener demo_xdg_listener = {.configure = demo_xdg_configure};
static void demo_menu_open(struct demo_pointer *p, uint32_t serial) {
  struct demo_menu *m = &p->menu;
  if (!m->wm) return;
  if (m->popup) { demo_menu_close(p); return; }
  m->owner = p;
  m->surface = wl_compositor_create_surface(m->compositor);
  m->xdg = xdg_wm_base_get_xdg_surface(m->wm, m->surface);
  xdg_surface_add_listener(m->xdg, &demo_xdg_listener, m);
  if (m->viewporter) m->viewport = wp_viewporter_get_viewport(m->viewporter, m->surface);
  struct xdg_positioner *pos = xdg_wm_base_create_positioner(m->wm);
  xdg_positioner_set_size(pos, 180, 96);
  xdg_positioner_set_anchor_rect(pos, p->x, p->y, 1, 1);
  xdg_positioner_set_anchor(pos, XDG_POSITIONER_ANCHOR_BOTTOM_RIGHT);
  xdg_positioner_set_gravity(pos, XDG_POSITIONER_GRAVITY_BOTTOM_RIGHT);
  xdg_positioner_set_constraint_adjustment(pos, 15);
  xdg_positioner_set_reactive(pos);
  m->popup = xdg_surface_get_popup(m->xdg, NULL, pos);
  xdg_popup_add_listener(m->popup, &demo_popup_listener, m);
  zwlr_layer_surface_v1_get_popup(m->layer, m->popup);
  xdg_popup_grab(m->popup, p->seat, serial);
  xdg_positioner_destroy(pos);
  wl_surface_commit(m->surface);
}
static void demo_wm_ping(void *data, struct xdg_wm_base *wm, uint32_t serial) { xdg_wm_base_pong(wm, serial); }
static const struct xdg_wm_base_listener demo_wm_listener = {.ping = demo_wm_ping};
