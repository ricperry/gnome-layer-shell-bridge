#define _POSIX_C_SOURCE 200809L
#include "layer-shell-server.h"
#include "fractional-scale-v1-server.h"
#include "viewporter-server.h"
#include "xdg-shell-server.h"
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdbool.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/file.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/mman.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>
#include <wayland-server.h>
#include "bridge-input.h"

/* A private display. A lazy, no-surface host connection supplies keymap/repeat. */
#include "bridge-protocol.h"
#include "bridge-private.h"
#include "bridge-popup.h"
static struct monitor *surface_output(struct surface *s);
static void output_enter(struct surface *s);
static void output_select(struct server *server, uint32_t index);
static bool surface_geometry(struct surface *s, int width, int height);
static void viewport_publish(struct surface *s);
static bool scale_protocols_init(struct server *s);
static const struct wl_output_interface output_impl;

static void forget_replaceable(struct surface *surface) {
  if (surface->replaceable) surface->replaceable->replace_slot = NULL;
  surface->replaceable = NULL;
}
static struct surface *record_surface(struct server *server, uint32_t id) {
  struct surface *s;
  wl_list_for_each(s, &server->input.surfaces, input_link)
    if (s->id == id) return s;
  return NULL;
}
static int stdout_ready(int fd, uint32_t mask, void *data) {
  struct server *s = data;
  if (mask & (WL_EVENT_ERROR | WL_EVENT_HANGUP)) {
    wl_display_terminate(s->display);
    return 0;
  }
  while (!wl_list_empty(&s->frames)) {
    struct output_frame *f = wl_container_of(s->frames.next, f, link);
    ssize_t n = write(fd, f->bytes + f->offset, f->length - f->offset);
    if (n < 0 && errno == EINTR)
      continue;
    if (n < 0 && (errno == EAGAIN || errno == EWOULDBLOCK))
      return 0;
    if (n <= 0) {
      wl_display_terminate(s->display);
      return 0;
    }
    if (f->replace_slot) { *f->replace_slot = NULL; f->replace_slot = NULL; }
    f->offset += (size_t)n;
    if (f->offset == f->length) {
      s->queued_bytes -= f->length;
      s->queued_records--;
      wl_list_remove(&f->link);
      free(f->bytes);
      free(f);
    }
  }
  /* epoll continues reporting pipe error/hangup while no image is pending. */
  wl_event_source_fd_update(s->stdout_source, 0);
  return 0;
}
static void put32(uint8_t *p, uint32_t n) {
  for (unsigned i = 0; i < 4; i++)
    p[i] = (uint8_t)(n >> (i * 8));
}
static void queue_record(struct server *server, uint8_t h[40],
                          const uint8_t *payload, uint32_t length) {
  put32(h + 32, length);
  if (server->input.enabled) h[3] = '2';
  uint32_t id = (uint32_t)h[4] | (uint32_t)h[5] << 8 |
                (uint32_t)h[6] << 16 | (uint32_t)h[7] << 24;
  struct surface *surface = server->input.enabled ? record_surface(server, id) : NULL;
  bool image = h[36] == LSB_IMAGE;
  if (surface && !image) forget_replaceable(surface);
  struct output_frame *f = surface && image ? surface->replaceable : NULL;
  size_t previous = f ? f->length : 0;
  if (server->queued_bytes - previous + 40 + length > 3u * (MAX_BYTES + 40) ||
      (!f && server->queued_records >= 1024)) {
    fprintf(stderr, "bridge: consumer backlog exceeded; stopping\n");
    wl_display_terminate(server->display);
    return;
  }
  bool fresh = !f;
  if (fresh) f = calloc(1, sizeof *f);
  if (!f) { wl_display_terminate(server->display); return; }
  uint8_t *bytes = realloc(f->bytes, 40 + length);
  if (!bytes) {
    if (fresh) free(f);
    wl_display_terminate(server->display); return;
  }
  f->bytes = bytes;
  f->length = 40 + length;
  memcpy(f->bytes, h, 40);
  if (length) memcpy(f->bytes + 40, payload, length);
  if (fresh) {
    wl_list_insert(server->frames.prev, &f->link);
    server->queued_records++;
  }
  server->queued_bytes -= previous;
  server->queued_bytes += f->length;
  if (surface && image) {
    surface->replaceable = f;
    f->replace_slot = &surface->replaceable;
  }
  wl_event_source_fd_update(server->stdout_source, WL_EVENT_WRITABLE);
}
static void emit(struct surface *s, int x, int y, int pw, int ph, int lw,
                 int lh, const uint8_t *pixels) {
  uint8_t h[40] = {'L', 'S', 'B', '1'};
  put32(h + 4, s->id);
  put32(h + 8, (uint32_t)x);
  put32(h + 12, (uint32_t)y);
  put32(h + 16, pw);
  put32(h + 20, ph);
  put32(h + 24, lw);
  put32(h + 28, lh);
  put32(h + 36, pixels ? 0 : 1);
  queue_record(s->server, h, pixels, pixels ? (uint32_t)pw * ph * 4 : 0);
}
static void destroy_request(struct wl_client *client,
                            struct wl_resource *resource) {
  wl_resource_destroy(resource);
}
static void buffer_gone(struct wl_listener *listener, void *data) {
  struct surface *s = wl_container_of(listener, s, buffer_destroy);
  wl_list_remove(&s->buffer_destroy.link);
  s->buffer = NULL;
}
static void clear_buffer(struct surface *s) {
  if (s->buffer)
    wl_list_remove(&s->buffer_destroy.link);
  s->buffer = NULL;
}
static void callback_destroy(struct wl_resource *resource) {
  struct callback *cb = wl_resource_get_user_data(resource);
  wl_list_remove(&cb->link);
  cb->surface->callback_count--;
  free(cb);
}
#include "bridge-render.c"
static void surface_destroy(struct wl_resource *resource) {
  struct surface *s = wl_resource_get_user_data(resource);
  render_forget(s);
  popup_remove(s);
  input_destroy(s);
  emit(s, 0, 0, 0, 0, 0, 0, NULL);
  clear_buffer(s);
  destroy_callbacks(&s->callbacks);
  destroy_callbacks(&s->ready_callbacks);
  destroy_callbacks(&s->paint_callbacks);
  struct configuration *cfg, *cfg_tmp;
  wl_list_for_each_safe(cfg, cfg_tmp, &s->configurations, link) {
    wl_list_remove(&cfg->link);
    free(cfg);
  }
  if (s->layer) {
    wl_resource_set_user_data(s->layer, NULL);
    zwlr_layer_surface_v1_send_closed(s->layer);
  }
  if (s->fractional) wl_resource_set_user_data(s->fractional, NULL);
  if (s->viewport) wl_resource_set_user_data(s->viewport, NULL);
  free(s);
}
static void attach(struct wl_client *client, struct wl_resource *resource,
                   struct wl_resource *buffer, int32_t x, int32_t y) {
  struct surface *s = wl_resource_get_user_data(resource);
  if (x || y) {
    wl_resource_post_error(resource, WL_SURFACE_ERROR_INVALID_OFFSET,
                           "attach offsets unsupported");
    return;
  }
  clear_buffer(s);
  s->buffer = buffer;
  s->attached = true;
  if (buffer)
    wl_resource_add_destroy_listener(buffer, &s->buffer_destroy);
}
static void damage(struct wl_client *c, struct wl_resource *r, int32_t x,
                   int32_t y, int32_t w, int32_t h) {
  if (w > 0 && h > 0) ((struct surface *)wl_resource_get_user_data(r))->surface_damage = true;
}
static void set_opaque_region(struct wl_client *c, struct wl_resource *r,
                              struct wl_resource *region) {}
static void set_input_region(struct wl_client *c, struct wl_resource *r,
                             struct wl_resource *region) {
  struct surface *s = wl_resource_get_user_data(r);
  s->pending_infinite = !region;
  if (region)
    pixman_region32_copy(&s->pending_input, wl_resource_get_user_data(region));
}
static void frame(struct wl_client *client, struct wl_resource *resource,
                  uint32_t id) {
  struct surface *s = wl_resource_get_user_data(resource);
  if (s->callback_count >= 64) {
    wl_client_post_no_memory(client); return;
  }
  struct callback *cb = calloc(1, sizeof *cb);
  if (!cb) {
    wl_client_post_no_memory(client);
    return;
  }
  cb->resource = wl_resource_create(client, &wl_callback_interface, 1, id);
  if (!cb->resource) {
    free(cb);
    wl_client_post_no_memory(client);
    return;
  }
  cb->surface = s;
  s->callback_count++;
  wl_list_insert(s->callbacks.prev, &cb->link);
  wl_resource_set_implementation(cb->resource, NULL, cb, callback_destroy);
}
static void transform(struct wl_client *c, struct wl_resource *r,
                      int32_t value) {
  if (value != WL_OUTPUT_TRANSFORM_NORMAL)
    wl_resource_post_error(r, WL_SURFACE_ERROR_INVALID_TRANSFORM,
                           "only normal transform supported");
}
static void scale(struct wl_client *c, struct wl_resource *r, int32_t value) {
  struct surface *s = wl_resource_get_user_data(r);
  if (value < 1 || value > 8) {
    wl_resource_post_error(r, WL_SURFACE_ERROR_INVALID_SCALE,
                           "scale must be 1..8");
    return;
  }
  s->pending.scale = value;
}
static bool configure(struct surface *s) {
  if (wl_list_length(&s->configurations) >= 32) {
    wl_client_post_no_memory(wl_resource_get_client(s->resource));
    return false;
  }
  struct state *p = &s->current;
  struct monitor *output = surface_output(s);
  const bool horizontal = (p->anchor & 12) == 12,
             vertical = (p->anchor & 3) == 3;
  if ((!p->width && !horizontal) || (!p->height && !vertical)) {
    wl_resource_post_error(s->layer, ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_SIZE,
                           "zero size needs opposite anchors");
    return false;
  }
  int64_t w =
      p->width ? p->width : (int64_t)output->width - p->left - p->right;
  int64_t h =
      p->height ? p->height : (int64_t)output->height - p->top - p->bottom;
  if (w < 1 || h < 1 || w > MAX_DIMENSION || h > MAX_DIMENSION) {
    wl_resource_post_error(s->layer, ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_SIZE,
                           "size outside 1..4096");
    return false;
  }
  struct configuration *cfg = calloc(1, sizeof *cfg);
  if (!cfg) {
    wl_client_post_no_memory(wl_resource_get_client(s->resource));
    return false;
  }
  s->serial = cfg->serial = wl_display_next_serial(s->server->display);
  wl_list_insert(s->configurations.prev, &cfg->link);
  zwlr_layer_surface_v1_send_configure(s->layer, s->serial, (uint32_t)w,
                                       (uint32_t)h);
  return true;
}
static bool place_surface(struct surface *s) {
  if (s->popup && s->popup->resource) return popup_place(s);
  struct state *p = &s->current;
  struct monitor *output = surface_output(s);
  int64_t x = ((int64_t)output->width - s->width) / 2;
  int64_t y = ((int64_t)output->height - s->height) / 2;
  if ((p->anchor & 12) == 12) x += ((int64_t)p->left - p->right) / 2;
  else if (p->anchor & 4) x = p->left;
  else if (p->anchor & 8) x = (int64_t)output->width - s->width - p->right;
  if ((p->anchor & 3) == 3) y += ((int64_t)p->top - p->bottom) / 2;
  else if (p->anchor & 1) y = p->top;
  else if (p->anchor & 2) y = (int64_t)output->height - s->height - p->bottom;
  if (x < -MAX_DIMENSION || x > MAX_DIMENSION * 2 ||
      y < -MAX_DIMENSION || y > MAX_DIMENSION * 2) {
    wl_resource_post_error(s->resource, WL_SURFACE_ERROR_INVALID_SIZE,
                           "margins outside supported range");
    return false;
  }
  s->x = output->x + x;
  s->y = output->y + y;
  return true;
}
static void commit(struct wl_client *client, struct wl_resource *resource) {
  struct surface *s = wl_resource_get_user_data(resource);
  struct damage_box changed = s->damage;
  bool full_damage = s->surface_damage;
  s->damage = (struct damage_box){0};
  s->surface_damage = false;
  s->committed = true;
  s->current = s->pending;
  if (s->popup && !popup_prepare(s)) { finish_callbacks(s); return; }
  if (!s->layer && !s->cursor_role && !s->server->input.enabled) {
    finish_callbacks(s);
    return;
  }
  if (surface_overlay(s)) output_enter(s);
  if (s->attached && !s->buffer) {
    s->attached = false;
    popup_dismiss(s);
    render_forget(s);
    s->mapped = false;
    s->pixel_bytes = 0;
    s->pixel_width = s->pixel_height = 0;
    s->viewport_published = false;
    if (s->layer) reset_layer_state(s);
    if (!surface_overlay(s))
      input_cursor_pixels(s, 0, 0, 0, 0, NULL);
    else
      emit(s, 0, 0, 0, 0, 0, 0, NULL);
    input_commit(s);
    popup_publish(s->server);
    finish_callbacks(s);
    return;
  }
  if (s->layer && (!s->serial || s->dirty)) {
    if (!configure(s))
      return;
    s->dirty = false;
  }
  if (!s->attached) {
    if (s->mapped && !surface_geometry(s, s->pixel_width, s->pixel_height))
      return;
    input_commit(s);
    viewport_publish(s);
    popup_children(s);
    popup_publish(s->server);
    finish_callbacks(s);
    return;
  }
  s->attached = false;
  if (s->layer && !s->acked) {
    wl_resource_post_error(s->layer,
                           ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_SURFACE_STATE,
                           "buffer before configure ack");
    return;
  }
  struct wl_shm_buffer *shm = wl_shm_buffer_get(s->buffer);
  if (!shm) {
    wl_resource_post_error(resource, WL_SURFACE_ERROR_INVALID_SIZE,
                           "only wl_shm buffers supported");
    return;
  }
  int w = wl_shm_buffer_get_width(shm), h = wl_shm_buffer_get_height(shm),
      stride = wl_shm_buffer_get_stride(shm);
  uint32_t format = wl_shm_buffer_get_format(shm);
  if (w < 1 || h < 1 || w > MAX_DIMENSION || h > MAX_DIMENSION ||
      stride < (int64_t)w * 4 || (uint64_t)w * h * 4 > MAX_BYTES ||
      (format != WL_SHM_FORMAT_ARGB8888 && format != WL_SHM_FORMAT_XRGB8888)) {
    wl_resource_post_error(resource, WL_SURFACE_ERROR_INVALID_SIZE,
                           "unsupported shm size, scale, or format");
    return;
  }
  if (!surface_geometry(s, w, h)) return;
  size_t retained = 0;
  struct surface *other;
  wl_list_for_each(other, &s->server->input.surfaces, input_link)
    retained += other->pixel_bytes;
  if (retained - s->pixel_bytes + (size_t)w * h * 4 > 64u * 1024u * 1024u) {
    wl_client_post_no_memory(client);
    return;
  }
  if (changed.x2 > w) changed.x2 = w;
  if (changed.y2 > h) changed.y2 = h;
  int dw = changed.x2 - changed.x1, dh = changed.y2 - changed.y1;
  bool patch = s->server->input.enabled && surface_overlay(s) && s->mapped &&
      s->pixel_width == w && s->pixel_height == h && s->pixel_format == format &&
      !full_damage && changed.set && dw > 0 && dh > 0 &&
      (uint64_t)dw * dh * 4 <= 256u * 1024u && (uint64_t)dw * dh * 2 <= (uint64_t)w * h &&
      wl_list_empty(&s->server->frames);
  int left = patch ? changed.x1 : 0, top = patch ? changed.y1 : 0;
  dw = patch ? dw : w; dh = patch ? dh : h;
  uint8_t *pixels = malloc((size_t)dw * dh * 4);
  if (!pixels) {
    wl_client_post_no_memory(client);
    return;
  }
  wl_shm_buffer_begin_access(shm);
  const uint8_t *data = wl_shm_buffer_get_data(shm);
  for (int y = 0; y < dh; y++)
    for (int x = 0; x < dw; x++) {
      uint32_t argb;
      memcpy(&argb, data + (size_t)(y + top) * stride + (x + left) * 4, 4);
      uint8_t *p = pixels + ((size_t)y * dw + x) * 4;
      p[0] = argb >> 16;
      p[1] = argb >> 8;
      p[2] = argb;
      p[3] = format == WL_SHM_FORMAT_XRGB8888 ? 255 : argb >> 24;
    }
  wl_shm_buffer_end_access(shm);
  int lw = s->width, lh = s->height;
  if (surface_overlay(s) && !place_surface(s)) {
    free(pixels);
    return;
  }
  s->mapped = true;
  s->pixel_bytes = (size_t)w * h * 4;
  s->pixel_width = w;
  s->pixel_height = h;
  s->pixel_format = format;
  if (!surface_overlay(s))
    input_cursor_pixels(s, w, h, lw, lh, pixels);
  else if (patch)
    emit_patch(s, left, top, dw, dh, pixels);
  else
    emit(s, s->x, s->y, w, h, lw, lh, pixels);
  input_commit(s);
  viewport_publish(s);
  popup_children(s);
  popup_publish(s->server);
  free(pixels);
  wl_buffer_send_release(s->buffer);
  clear_buffer(s);
  finish_callbacks(s);
}
static const struct wl_surface_interface surface_impl = {
    .destroy = destroy_request,
    .attach = attach,
    .damage = damage,
    .frame = frame,
    .set_opaque_region = set_opaque_region,
    .set_input_region = set_input_region,
    .commit = commit,
    .set_buffer_transform = transform,
    .set_buffer_scale = scale,
    .damage_buffer = damage_buffer,
};
static void region_change(struct wl_resource *r, int32_t x, int32_t y,
                           int32_t w, int32_t h, bool subtract) {
  /* Only [0,4096)^2 can ever intersect a supported surface. Clipping before
   * arithmetic also bounds pathological client region coordinates. */
  int64_t right = (int64_t)x + w, bottom = (int64_t)y + h;
  if (x < 0) x = 0;
  if (y < 0) y = 0;
  if (right > MAX_DIMENSION) right = MAX_DIMENSION;
  if (bottom > MAX_DIMENSION) bottom = MAX_DIMENSION;
  if (w <= 0 || h <= 0 || right <= x || bottom <= y)
    return;
  pixman_region32_t *region = wl_resource_get_user_data(r), box;
  if (subtract) {
    pixman_region32_init_rect(&box, x, y, right - x, bottom - y);
    pixman_region32_subtract(region, region, &box);
    pixman_region32_fini(&box);
  } else {
    pixman_region32_union_rect(region, region, x, y, right - x, bottom - y);
  }
  if (pixman_region32_n_rects(region) > 2048)
    wl_resource_post_error(r, WL_DISPLAY_ERROR_NO_MEMORY, "input region too complex");
}
static void region_add(struct wl_client *c, struct wl_resource *r, int32_t x,
                       int32_t y, int32_t w, int32_t h) {
  region_change(r, x, y, w, h, false);
}
static void region_subtract(struct wl_client *c, struct wl_resource *r, int32_t x,
                            int32_t y, int32_t w, int32_t h) {
  region_change(r, x, y, w, h, true);
}
static void region_destroy(struct wl_resource *r) {
  pixman_region32_t *region = wl_resource_get_user_data(r);
  pixman_region32_fini(region);
  free(region);
}
static const struct wl_region_interface region_impl = {
    .destroy = destroy_request,
    .add = region_add,
    .subtract = region_subtract};
static void create_region(struct wl_client *client,
                          struct wl_resource *resource, uint32_t id) {
  struct wl_resource *r =
      wl_resource_create(client, &wl_region_interface, 1, id);
  if (!r) {
    wl_client_post_no_memory(client);
    return;
  }
  pixman_region32_t *region = malloc(sizeof *region);
  if (!region) {
    wl_resource_destroy(r);
    wl_client_post_no_memory(client);
    return;
  }
  pixman_region32_init(region);
  wl_resource_set_implementation(r, &region_impl, region, region_destroy);
}
static void create_surface(struct wl_client *client,
                           struct wl_resource *resource, uint32_t id) {
  struct server *server = wl_resource_get_user_data(resource);
  if (wl_list_length(&server->input.surfaces) >= 64 || server->next_id == UINT32_MAX) {
    wl_client_post_no_memory(client);
    return;
  }
  struct surface *s = calloc(1, sizeof *s);
  if (!s) {
    wl_client_post_no_memory(client);
    return;
  }
  s->server = server;
  s->id = ++s->server->next_id;
  s->pending.scale = s->current.scale = 1;
  s->buffer_destroy.notify = buffer_gone;
  wl_list_init(&s->callbacks);
  wl_list_init(&s->ready_callbacks);
  wl_list_init(&s->paint_callbacks);
  wl_list_init(&s->configurations);
  s->resource = wl_resource_create(client, &wl_surface_interface,
                                   wl_resource_get_version(resource), id);
  if (!s->resource) {
    free(s);
    wl_client_post_no_memory(client);
    return;
  }
  pixman_region32_init(&s->pending_input);
  pixman_region32_init(&s->current_input);
  pixman_region32_init(&s->published_input);
  s->pending_infinite = s->current_infinite = true;
  wl_list_insert(s->server->input.surfaces.prev, &s->input_link);
  wl_resource_set_implementation(s->resource, &surface_impl, s,
                                 surface_destroy);
}
static const struct wl_compositor_interface compositor_impl = {
    .create_surface = create_surface, .create_region = create_region};
static void bind_compositor(struct wl_client *client, void *data,
                            uint32_t version, uint32_t id) {
  struct wl_resource *r =
      wl_resource_create(client, &wl_compositor_interface, version, id);
  if (!r) {
    wl_client_post_no_memory(client);
    return;
  }
  wl_resource_set_implementation(r, &compositor_impl, data, NULL);
}
static void layer_destroy(struct wl_resource *resource) {
  struct surface *s = wl_resource_get_user_data(resource);
  if (s) {
    popup_remove(s);
    input_unmap(s);
    emit(s, 0, 0, 0, 0, 0, 0, NULL);
    s->layer = NULL;
    render_forget(s);
    s->mapped = false;
    s->pixel_bytes = 0;
  }
}
static void set_size(struct wl_client *c, struct wl_resource *r, uint32_t w,
                     uint32_t h) {
  struct surface *s = wl_resource_get_user_data(r);
  if (!s)
    return;
  if (w > MAX_DIMENSION || h > MAX_DIMENSION) {
    wl_resource_post_error(r, ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_SIZE,
                           "size over 4096");
    return;
  }
  if (s->pending.width != w || s->pending.height != h)
    s->dirty = true;
  s->pending.width = w;
  s->pending.height = h;
}
static void set_anchor(struct wl_client *c, struct wl_resource *r,
                       uint32_t anchor) {
  struct surface *s = wl_resource_get_user_data(r);
  if (!s)
    return;
  if (anchor & ~15u) {
    wl_resource_post_error(r, ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_ANCHOR,
                           "invalid anchor");
    return;
  }
  s->pending.anchor = anchor;
}
static void set_margin(struct wl_client *c, struct wl_resource *r, int32_t t,
                       int32_t ri, int32_t b, int32_t l) {
  struct surface *s = wl_resource_get_user_data(r);
  if (!s)
    return;
  s->pending.top = t;
  s->pending.right = ri;
  s->pending.bottom = b;
  s->pending.left = l;
}
static void set_zone(struct wl_client *c, struct wl_resource *r, int32_t zone) {
  if (zone != -1 && zone != 0)
    wl_resource_post_error(r, ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_SURFACE_STATE,
                           "exclusive zones unsupported");
}
static void set_keyboard(struct wl_client *c, struct wl_resource *r,
                         uint32_t mode) {
  struct surface *s = wl_resource_get_user_data(r);
  if (!s) return;
  if (mode != 0 && mode != 2)
    wl_resource_post_error(
        r, ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_KEYBOARD_INTERACTIVITY,
        "only none and on_demand keyboard modes are supported");
  else s->pending.keyboard_mode = mode;
}
static void ack(struct wl_client *c, struct wl_resource *r, uint32_t serial) {
  struct surface *s = wl_resource_get_user_data(r);
  if (!s)
    return;
  struct configuration *cfg, *tmp;
  bool found = false;
  wl_list_for_each(cfg, &s->configurations, link) if (cfg->serial == serial) {
    found = true;
    break;
  }
  if (!found) {
    wl_resource_post_error(r, ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_SURFACE_STATE,
                           "unknown configure serial");
    return;
  }
  wl_list_for_each_safe(cfg, tmp, &s->configurations, link) {
    bool last = cfg->serial == serial;
    wl_list_remove(&cfg->link);
    free(cfg);
    if (last)
      break;
  }
  s->acked = serial;
}
static void set_layer(struct wl_client *c, struct wl_resource *r,
                      uint32_t layer) {
  if (layer != ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY)
    wl_resource_post_error(r, ZWLR_LAYER_SURFACE_V1_ERROR_INVALID_SURFACE_STATE,
                           "only overlay layer supported");
}
static const struct zwlr_layer_surface_v1_interface layer_impl = {
    .set_size = set_size,
    .set_anchor = set_anchor,
    .set_exclusive_zone = set_zone,
    .set_margin = set_margin,
    .set_keyboard_interactivity = set_keyboard,
    .get_popup = popup_parent,
    .ack_configure = ack,
    .destroy = destroy_request,
    .set_layer = set_layer,
};
static void get_layer(struct wl_client *client, struct wl_resource *resource,
                      uint32_t id, struct wl_resource *surface,
                      struct wl_resource *output, uint32_t layer,
                      const char *namespace) {
  if (!wl_resource_instance_of(surface, &wl_surface_interface, &surface_impl)) {
    wl_resource_post_error(resource, ZWLR_LAYER_SHELL_V1_ERROR_ROLE,
                           "foreign surface");
    return;
  }
  struct surface *s = wl_resource_get_user_data(surface);
  if (s->role) {
    wl_resource_post_error(resource, ZWLR_LAYER_SHELL_V1_ERROR_ROLE,
                           "surface already has a role");
    return;
  }
  if (s->committed || s->attached) {
    wl_resource_post_error(resource,
                           ZWLR_LAYER_SHELL_V1_ERROR_ALREADY_CONSTRUCTED,
                           "surface already used");
    return;
  }
  if (layer != ZWLR_LAYER_SHELL_V1_LAYER_OVERLAY) {
    wl_resource_post_error(resource, ZWLR_LAYER_SHELL_V1_ERROR_INVALID_LAYER,
                           "only overlay layer supported");
    return;
  }
  s->layer = wl_resource_create(client, &zwlr_layer_surface_v1_interface,
                                wl_resource_get_version(resource), id);
  if (!s->layer) {
    wl_client_post_no_memory(client);
    return;
  }
  s->role = true;
  if (output) {
    if (!wl_resource_instance_of(output, &wl_output_interface, &output_impl)) {
      wl_resource_post_error(resource, ZWLR_LAYER_SHELL_V1_ERROR_ROLE, "foreign output");
      return;
    }
    s->selected_output = ((struct output *)wl_resource_get_user_data(output))->monitor;
  }
  wl_resource_set_implementation(s->layer, &layer_impl, s, layer_destroy);
  fprintf(stderr, "bridge: layer surface %u namespace=%s\n", s->id, namespace);
}
static const struct zwlr_layer_shell_v1_interface shell_impl = {
    .get_layer_surface = get_layer, .destroy = destroy_request};
static void bind_shell(struct wl_client *client, void *data, uint32_t version,
                       uint32_t id) {
  struct wl_resource *r =
      wl_resource_create(client, &zwlr_layer_shell_v1_interface, version, id);
  if (!r) {
    wl_client_post_no_memory(client);
    return;
  }
  wl_resource_set_implementation(r, &shell_impl, data, NULL);
}
#include "bridge-output.c"
#include "bridge-viewport.c"
static int stop(int signal_number, void *data) {
  wl_display_terminate(data);
  return 0;
}
static int parse_dimension(const char *text) {
  char *end;
  errno = 0;
  long n = strtol(text, &end, 10);
  return errno || *end || n < 1 || n > MAX_DIMENSION ? 0 : (int)n;
}
struct private_socket {
  char path[sizeof(((struct sockaddr_un *)0)->sun_path)];
  char lock_path[sizeof(((struct sockaddr_un *)0)->sun_path) + 5];
  struct stat socket_stat, lock_stat;
  int lock_fd;
};
static void unlink_owned(const char *path, const struct stat *owned) {
  struct stat current;
  if (owned->st_ino && lstat(path, &current) == 0 &&
      current.st_dev == owned->st_dev && current.st_ino == owned->st_ino)
    unlink(path);
}
static void close_private_socket(struct private_socket *p) {
  unlink_owned(p->path, &p->socket_stat);
  unlink_owned(p->lock_path, &p->lock_stat);
  if (p->lock_fd >= 0)
    close(p->lock_fd);
}
static int add_private_socket(struct wl_display *display, const char *name,
                              struct private_socket *p) {
  const char *runtime = getenv("XDG_RUNTIME_DIR");
  const char *desktop = getenv("WAYLAND_DISPLAY");
  if (!runtime || runtime[0] != '/' || !*name || !strcmp(name, ".") ||
      !strcmp(name, "..") || strchr(name, '/')) {
    errno = EINVAL;
    return -1;
  }
  for (const unsigned char *c = (const unsigned char *)name; *c; c++) {
    if (*c < 32 || *c == 127) {
      errno = EINVAL;
      return -1;
    }
  }
  if (snprintf(p->path, sizeof(p->path), "%s/%s", runtime, name) >=
      (int)sizeof(p->path)) {
    errno = ENAMETOOLONG;
    return -1;
  }
  if (desktop && (!strcmp(desktop, name) || !strcmp(desktop, p->path))) {
    errno = EADDRINUSE;
    return -1;
  }
  snprintf(p->lock_path, sizeof(p->lock_path), "%s.lock", p->path);
  // Never use libwayland's stale-socket removal on an arbitrary runtime name.
  // O_EXCL and bind() both fail without replacing existing files or symlinks.
  p->lock_fd = open(p->lock_path, O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW |
                   O_RDWR, 0600);
  if (p->lock_fd < 0)
    return -1;
  int fd = -1;
  if (fstat(p->lock_fd, &p->lock_stat) < 0 ||
      flock(p->lock_fd, LOCK_EX | LOCK_NB) < 0)
    goto fail;
  fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
  struct sockaddr_un address = {.sun_family = AF_UNIX};
  memcpy(address.sun_path, p->path, strlen(p->path) + 1);
  if (fd < 0 || bind(fd, (struct sockaddr *)&address, sizeof(address)) < 0)
    goto fail;
  if (lstat(p->path, &p->socket_stat) < 0 || listen(fd, 128) < 0 ||
      wl_display_add_socket_fd(display, fd) < 0)
    goto fail;
  return 0; // libwayland owns fd; we own the pathname and lock.
fail: {
  int saved_errno = errno;
  if (fd >= 0)
    close(fd);
  close_private_socket(p);
  p->lock_fd = -1;
  errno = saved_errno;
  return -1;
}
}
#include "bridge-keyboard.c"
#include "bridge-touch.c"
#include "bridge-input.c"
#include "bridge-text.c"
#include "bridge-popup.c"

int main(int argc, char **argv) {
  const char *socket = "layer-shell-bridge-0", *default_output = NULL;
  struct server s = {.width = 1920, .height = 1080};
  struct private_socket endpoint = {.lock_fd = -1};
  wl_list_init(&s.outputs);
  wl_list_init(&s.frames);
  wl_list_init(&s.input.surfaces);
  wl_list_init(&s.input.pointers);
  wl_list_init(&s.input.keyboards);
  wl_list_init(&s.input.text_inputs);
  wl_list_init(&s.input.touches);
  s.input.keymap_fd = -1;
  for (int i = 1; i < argc; i++) {
    if (!strcmp(argv[i], "--help")) {
      puts("bridge-helper [--socket NAME] [--width 1..4096] [--height "
           "1..4096] [--interactive] [--host-display NAME] [--output NAME X Y WIDTH HEIGHT PIXEL_WIDTH PIXEL_HEIGHT SCALE120]... [--default-output NAME]\nDefault stdout: LSB1 frames. Interactive: LSB2 records and LSI2 stdin.");
      return 0;
    }
    if (!strcmp(argv[i], "--interactive")) {
      s.input.enabled = true;
      continue;
    }
    if (!strcmp(argv[i], "--output")) {
      if (i + 8 >= argc || s.monitor_count == MAX_OUTPUTS) {
        fprintf(stderr, "--output needs NAME X Y WIDTH HEIGHT PIXEL_WIDTH PIXEL_HEIGHT SCALE120 (max 16 outputs)\n");
        return 2;
      }
      struct monitor *m = &s.monitors[s.monitor_count++];
      m->server = &s;
      if (!*argv[i + 1] || strlen(argv[i + 1]) >= sizeof m->name) return 2;
      strcpy(m->name, argv[++i]);
      int *fields[] = {&m->x, &m->y, &m->width, &m->height,
                      &m->pixel_width, &m->pixel_height, &m->scale};
      for (unsigned f = 0; f < 7; f++) {
        char *end;
        errno = 0;
        long value = strtol(argv[++i], &end, 10);
        if (errno || !*argv[i] || *end || value < (f < 2 ? -32768 : 1) ||
            value > (f == 6 ? 960 : 32768)) return 2;
        *fields[f] = (int)value;
      }
      if (m->scale < 120) return 2;
      for (unsigned j = 0; j + 1 < s.monitor_count; j++)
        if (!strcmp(m->name, s.monitors[j].name)) return 2;
      continue;
    }
    if (i + 1 == argc) {
      fprintf(stderr, "missing argument\n");
      return 2;
    }
    if (!strcmp(argv[i], "--socket"))
      socket = argv[++i];
    else if (!strcmp(argv[i], "--default-output"))
      default_output = argv[++i];
    else if (!strcmp(argv[i], "--host-display"))
      s.input.host_display = argv[++i];
    else if (!strcmp(argv[i], "--width"))
      s.width = parse_dimension(argv[++i]);
    else if (!strcmp(argv[i], "--height"))
      s.height = parse_dimension(argv[++i]);
    else {
      fprintf(stderr, "unknown argument: %s\n", argv[i]);
      return 2;
    }
  }
  if (!s.width || !s.height || !*socket || strchr(socket, '/')) {
    fprintf(stderr, "invalid dimensions or socket basename\n");
    return 2;
  }
  if (s.input.host_display && !strcmp(s.input.host_display, socket)) {
    fprintf(stderr, "bridge: host display must differ from private display\n"); return 2;
  }
  if (!s.monitor_count) {
    s.monitor_count = 1;
    s.monitors[0] = (struct monitor){.server = &s, .name = "BRIDGE-1",
      .width = s.width, .height = s.height, .pixel_width = s.width,
      .pixel_height = s.height, .scale = 120};
  }
  if (default_output) {
    unsigned index = 0;
    while (index < s.monitor_count && strcmp(s.monitors[index].name, default_output)) index++;
    if (index == s.monitor_count) { fprintf(stderr, "unknown default output\n"); return 2; }
    s.default_monitor = index;
  }
  signal(SIGPIPE, SIG_IGN);
  s.display = wl_display_create();
  if (!s.display)
    return 1;
  struct wl_event_loop *loop = wl_display_get_event_loop(s.display);
  int flags = fcntl(STDOUT_FILENO, F_GETFL);
  if (flags < 0 || fcntl(STDOUT_FILENO, F_SETFL, flags | O_NONBLOCK) < 0) {
    fprintf(stderr, "bridge: stdout must be a writable pipe\n");
    wl_display_destroy(s.display);
    return 1;
  }
  s.stdout_source =
      wl_event_loop_add_fd(loop, STDOUT_FILENO, 0, stdout_ready, &s);
  struct wl_event_source *term =
      wl_event_loop_add_signal(loop, SIGTERM, stop, s.display);
  struct wl_event_source *intr =
      wl_event_loop_add_signal(loop, SIGINT, stop, s.display);
  if (!s.stdout_source || !term || !intr ||
      wl_display_init_shm(s.display) < 0 ||
      !wl_global_create(s.display, &wl_compositor_interface, 4, &s,
                        bind_compositor) ||
      !outputs_init(&s) ||
      !scale_protocols_init(&s) ||
      !wl_global_create(s.display, &zwlr_layer_shell_v1_interface, 4, &s,
                        bind_shell) ||
      !input_init(&s) || !popup_init(&s) || !text_init(&s) ||
      add_private_socket(s.display, socket, &endpoint) < 0) {
    fprintf(stderr, "bridge: startup failed: %s\n", strerror(errno));
    wl_display_destroy(s.display);
    return 1;
  }
  fprintf(stderr, "bridge: ready WAYLAND_DISPLAY=%s output=%dx%d\n", socket,
          s.width, s.height);
  wl_display_run(s.display);
  wl_display_destroy_clients(s.display);
  wl_event_source_remove(term);
  wl_event_source_remove(intr);
  wl_event_source_remove(s.stdout_source);
  if (s.input.source)
    wl_event_source_remove(s.input.source);
  keyboard_close_host(&s);
  struct output_frame *f, *tmp;
  wl_list_for_each_safe(f, tmp, &s.frames, link) {
    wl_list_remove(&f->link);
    free(f->bytes);
    free(f);
  }
  wl_display_destroy(s.display);
  close_private_socket(&endpoint);
  return 0;
}
