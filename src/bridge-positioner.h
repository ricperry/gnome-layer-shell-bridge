#ifndef BRIDGE_POSITIONER_H
#define BRIDGE_POSITIONER_H
#include <stdbool.h>
#include <stdint.h>
struct popup_box { int32_t x, y, width, height; };
struct popup_rules {
  int32_t width, height, x, y, anchor_width, anchor_height, offset_x, offset_y;
  uint32_t anchor, gravity, adjustment, parent_serial;
  int32_t parent_width, parent_height;
  bool reactive;
};
bool popup_position(const struct popup_rules *, struct popup_box bounds,
                    struct popup_box *result);
#endif
