#include "types.h"

Reference + { RefPoint *point; char *text; };
static RefPoint point_data = {7, 9};
static Reference.point point_value = {2, &point_data};
static Reference.text text_value = {3, "abc"};

int deref<Reference.point *value>(void) { return value->label+value->point->x+value->point->y; }
int deref<Reference.text *value>(void) { return value->label+value->text[1]; }
int pair_refs<Reference.point *left, Reference.number *right>(void) { return 701; }
int ref_mode<Reference.point *value, RefMode.active *mode>(int bias) { return 800+bias; }
Reference *point_ptr(void) { return &point_value; }
Reference *text_ptr(void) { return &text_value; }
int point_index(void) { return get_subtype_index(Reference.point); }
int text_index(void) { return get_subtype_index(Reference.text); }
