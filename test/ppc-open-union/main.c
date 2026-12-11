#include "types.h"

int puts(const char *);
void free(void *);
#ifdef REPORT_INDICES
int printf(const char *, ...);
#endif
static Value.number global_number = {5, 42};
static Value global_empty = {.label=7};
static Value.number global_zero_number = {8, 0};

int value_code<Value.void *value>(void) { return value->label; }
int value_code<Value.number *value>(void) { return value->label+value->number; }
int value_pair<Value *left, Value *right>(void) {
  return get_spec_var_index(left)*10+get_spec_var_index(right);
}
int value_mode<Value *value, ValueMode *mode>(int bias) {
  return get_spec_var_index(value)*10+get_spec_var_index(mode)+bias;
}
int value_view<Value *value, ValueView *view>(void) {
  return get_spec_var_index(value)*10+get_spec_var_index(view);
}
int value_link<ValueView *view, Value *value, ValueLink *link>(void) {
  return get_spec_var_index(view)*100+get_spec_var_index(value)*10+get_spec_var_index(link);
}

int main(void) {
  if (get_spec_size(Value) != 6 || sizeof(Value) != sizeof(Value.number) || _Alignof(Value) != 16)
    return 1;
  Value values[6] = {global_number, *point_ptr(), *text_ptr(), *real_ptr(), *numbers_ptr(), global_empty};
  int expected[6] = {47, 18, 101, 29, 30, 7};
  for (int i = 0; i < 6; i++) {
    Value copy = values[i];
    if (value_code<&values[i]>() != expected[i] || value_code<&copy>() != expected[i]) return 2;
  }
  if (global_zero_number.number != 0 || value_code<&global_zero_number>() != 8 ||
      get_spec_var_index(&global_zero_number) != get_subtype_index(Value.number)) return 3;
  Value *allocated = create_spec(Value);
  *allocated = values[2];
  if (value_code<allocated>() != 101) return 4;
  init_spec(Value.void, allocated);
  if (get_spec_var_index(allocated) != 0 || value_code<allocated>() != 3) return 5;
  free(allocated);
  int indices[6] = {0, get_subtype_index(Value.number), point_index(), text_index(), real_index(), numbers_index()};
  for (int i = 0; i < 6; i++) {
    Value *left = get_spec_ptr(Value, indices[i]);
    for (int j = 0; j < 6; j++) {
      Value *right = get_spec_ptr(Value, indices[j]);
      int code = i == 2 && j == 1 ? 701 : i == 1 && j == 5 ? 702 : indices[i]*10+indices[j];
      if (value_pair<left, right>() != code) return 6;
    }
    for (int j = 0; j < 2; j++) {
      ValueMode *mode = get_spec_ptr(ValueMode, j);
      ValueView *view = get_spec_ptr(ValueView, j);
      if (value_mode<left, mode>(3) != (i == 2 && j == 1 ? 803 : indices[i]*10+j+3) ||
          value_view<left, view>() != (i == 4 && j == 1 ? 900 : indices[i]*10+j)) return 7;
      for (int k = 0; k < 2; k++) {
        ValueLink *link = get_spec_ptr(ValueLink, k);
        if (value_link<view, left, link>() != (j == 1 && i == 5 && k == 1 ? 1001 : j*100+indices[i]*10+k)) return 8;
      }
    }
  }
#ifdef REPORT_INDICES
  printf("%d %d %d %d %d\n", indices[1], indices[2], indices[3], indices[4], indices[5]);
#endif
  puts("open union registry OK");
  return 0;
}
