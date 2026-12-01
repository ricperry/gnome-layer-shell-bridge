#include "bridge-positioner.h"
#include <limits.h>
/* xdg enums: none, top, bottom, left, right, top_left, bottom_left,
 * top_right, bottom_right. Horizontal and vertical calculations are independent. */
static int direction(uint32_t value, bool horizontal) {
  if (horizontal) {
    if (value == 3 || value == 5 || value == 6) return -1;
    if (value == 4 || value == 7 || value == 8) return 1;
  } else {
    if (value == 1 || value == 5 || value == 7) return -1;
    if (value == 2 || value == 6 || value == 8) return 1;
  }
  return 0;
}
static int64_t position(int64_t start, int64_t extent, int anchor, int gravity,
                        int64_t size, int64_t offset) {
  return start + (anchor < 0 ? 0 : anchor > 0 ? extent : extent / 2) + offset -
      (gravity < 0 ? size : gravity > 0 ? 0 : size / 2);
}
static void axis(const struct popup_rules *r, bool horizontal, int64_t low,
                  int64_t high, int64_t *pos, int64_t *size) {
  int a = direction(r->anchor, horizontal), g = direction(r->gravity, horizontal);
  int64_t start = horizontal ? r->x : r->y;
  int64_t extent = horizontal ? r->anchor_width : r->anchor_height;
  int64_t offset = horizontal ? r->offset_x : r->offset_y;
  *size = horizontal ? r->width : r->height;
  *pos = position(start, extent, a, g, *size, offset);
  uint32_t flip = horizontal ? 4 : 8, slide = horizontal ? 1 : 2, resize = horizontal ? 16 : 32;
  if ((*pos < low || *pos + *size > high) && (r->adjustment & flip)) {
    int64_t flipped = position(start, extent, -a, -g, *size, offset);
    if (flipped >= low && flipped + *size <= high) *pos = flipped;
  }
  if ((*pos < low || *pos + *size > high) && (r->adjustment & slide)) {
    if (*size <= high - low) {
      if (*pos < low) *pos = low;
      if (*pos + *size > high) *pos = high - *size;
    } else {
      *pos = g < 0 ? high - *size : low;
    }
  }
  if (r->adjustment & resize) {
    int64_t end = *pos + *size;
    if (*pos < low) *pos = low;
    if (end > high) end = high;
    if (end <= *pos) { *pos = low; end = low + 1; }
    *size = end - *pos;
  }
}
bool popup_position(const struct popup_rules *r, struct popup_box bounds,
                    struct popup_box *result) {
  if (r->width <= 0 || r->height <= 0 || r->anchor_width <= 0 || r->anchor_height <= 0)
    return false;
  int64_t x, y, w, h;
  axis(r, true, bounds.x, (int64_t)bounds.x + bounds.width, &x, &w);
  axis(r, false, bounds.y, (int64_t)bounds.y + bounds.height, &y, &h);
  if (x < INT32_MIN || x > INT32_MAX || y < INT32_MIN || y > INT32_MAX ||
      w < 1 || w > 4096 || h < 1 || h > 4096) return false;
  *result = (struct popup_box){x, y, w, h};
  return true;
}
