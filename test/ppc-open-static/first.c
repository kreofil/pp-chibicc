#include "types.h"

OpenColor + { blue };
OpenShape + { struct { int width; } box; };
static OpenShape.box box_value = {7, {19}};

int color<OpenColor.blue *x>(void) { return 20; }
int shape<OpenShape.box *x>(void) { return 20; }
int blue_index(void) { return get_subtype_index(OpenColor.blue); }
int box_index(void) { return get_subtype_index(OpenShape.box); }
OpenShape *box_ptr(void) { return &box_value; }
int check_payloads(void) { return box_value.id == 7 && box_value.box.width == 19; }
