#include "types.h"

Value + { ValuePoint point; char text[8]; };
static Value.point point_value = {2, {7, 9}};
static Value.text text_value = {3, "abc"};

int value_code<Value.point *value>(void) { return value->label+value->point.x+value->point.y; }
int value_code<Value.text *value>(void) { return value->label+value->text[1]; }
int value_pair<Value.point *left, Value.number *right>(void) { return 701; }
int value_mode<Value.point *value, ValueMode.active *mode>(int bias) { return 800+bias; }
Value *point_ptr(void) { return &point_value; }
Value *text_ptr(void) { return &text_value; }
int point_index(void) { return get_subtype_index(Value.point); }
int text_index(void) { return get_subtype_index(Value.text); }
