#include "types.h"

OpenColor + { green };
OpenShape + { double circle; };
static OpenShape.circle circle_value = {9, 2.5};

int color<OpenColor.green *x>(void) { return 30; }
int shape<OpenShape.circle *x>(void) { return 30; }
int green_index(void) { return get_subtype_index(OpenColor.green); }
int circle_index(void) { return get_subtype_index(OpenShape.circle); }
OpenShape *circle_ptr(void) { return &circle_value; }
