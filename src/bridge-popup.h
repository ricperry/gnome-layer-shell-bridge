#include "bridge-positioner.h"
struct popup_configuration {
  struct wl_list link;
  uint32_t serial;
  struct popup_box box;
};
struct popup {
  struct surface *surface, *parent;
  struct wl_resource *base, *xdg, *resource;
  struct popup_rules rules;
  struct wl_list configurations;
  struct popup_box acknowledged, current, pending_geometry, geometry;
  bool initial, acked, pending_ack, geometry_set, pending_geometry_set, done, grabbed, destroying;
  uint64_t order;
};
static bool popup_init(struct server *);
static bool popup_prepare(struct surface *);
static bool popup_place(struct surface *);
static bool surface_overlay(struct surface *s) { return s->layer || (s->popup && s->popup->resource); }
static struct surface *popup_root(struct surface *);
static void popup_children(struct surface *);
static void popup_remove(struct surface *);
static void popup_parent(struct wl_client *, struct wl_resource *, struct wl_resource *);
static void popup_publish(struct server *);
static void popup_dismiss(struct surface *);
static void popup_press(struct surface *, uint32_t);
static void popup_forget(struct surface *);
