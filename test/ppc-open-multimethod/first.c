#include "types.h"

MultiColor + { blue };
MultiShape + { struct { int width; } box; };
static MultiColor.blue blue_value = {7};
static MultiShape.box box_value = {9, {19}};

int cross<MultiColor.blue *left, MultiShape.box *right>(int bias) { return 900+bias; }
int mixed<MultiColor.blue *left, MultiKind.one *right>(void) { return 601; }
int triple<MultiColor.blue *left, MultiKind.one *middle, MultiShape.box *right>(void) { return 701; }
int blue_index(void) { return get_subtype_index(MultiColor.blue); }
int box_index(void) { return get_subtype_index(MultiShape.box); }
int known_cross(void) { return cross<&blue_value, &box_value>(3); }
int check_payload(void) {
  return blue_value.id == 7 && box_value.id == 9 && box_value.box.width == 19 && known_cross() == 903;
}
