#include "types.h"

MultiColor + { green };
MultiShape + { double circle; };

int cross<MultiColor.green *left, MultiShape.circle *right>(int bias) { return 800+bias; }
int green_index(void) { return get_subtype_index(MultiColor.green); }
int circle_index(void) { return get_subtype_index(MultiShape.circle); }
