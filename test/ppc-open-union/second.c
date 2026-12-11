#include "types.h"

Value + { double real; long numbers[2]; };
static Value.real real_value = {4, 2.5};
static Value.numbers numbers_value = {6, {11, 13}};

int value_code<Value.real *value>(void) { return value->label+(int)(value->real*10); }
int value_code<Value.numbers *value>(void) { return value->label+value->numbers[0]+value->numbers[1]; }
int value_pair<Value.number *left, Value.numbers *right>(void) { return 702; }
int value_view<Value.real *value, ValueView.clear *view>(void) { return 900; }
int value_link<ValueView.clear *view, Value.numbers *value, ValueLink.tag *link>(void) { return 1001; }
Value *real_ptr(void) { return &real_value; }
Value *numbers_ptr(void) { return &numbers_value; }
int real_index(void) { return get_subtype_index(Value.real); }
int numbers_index(void) { return get_subtype_index(Value.numbers); }
