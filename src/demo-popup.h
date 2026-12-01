struct demo_pointer;
struct demo_menu {
  struct demo_pointer *owner;
  struct wl_compositor *compositor;
  struct wl_shm *shm;
  struct xdg_wm_base *wm;
  struct zwlr_layer_surface_v1 *layer;
  struct wp_viewporter *viewporter;
  struct wp_viewport *viewport;
  struct wl_surface *surface;
  struct xdg_surface *xdg;
  struct xdg_popup *popup;
  unsigned scale120;
  int width, height, x, y;
  bool pressed, opened;
};
static void demo_menu_open(struct demo_pointer *, uint32_t);
static void demo_menu_close(struct demo_pointer *);
