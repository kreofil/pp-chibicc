#include "types.h"

int puts(const char *);
void free(void *);
#ifdef REPORT_INDICES
int printf(const char *, ...);
#endif
static int number_data = 42;
static Reference.number global_number = {5, &number_data};
static Reference global_empty = {.label=7, .void=nullptr};
static Reference.number global_null_number = {8, nullptr};

int deref<Reference.void *value>(void) { return value->label; }
int deref<Reference.number *value>(void) { return value->label+(value->number ? *value->number : 100); }
int pair_refs<Reference *left, Reference *right>(void) {
  return get_spec_var_index(left)*10+get_spec_var_index(right);
}
int ref_mode<Reference *value, RefMode *mode>(int bias) {
  return get_spec_var_index(value)*10+get_spec_var_index(mode)+bias;
}
int ref_checked<RefFlag *flag, Reference *value>(void) {
  return get_spec_var_index(flag)*10+get_spec_var_index(value);
}

int main(void) {
  if (get_spec_size(Reference) != 6 || sizeof(Reference) != sizeof(Reference.number))
    return 1;
  Reference values[6] = {global_number, *point_ptr(), *text_ptr(), *real_ptr(), *indirect_ptr(), global_empty};
  int expected[6] = {47, 18, 101, 29, 17, 7};
  for (int i = 0; i < 6; i++) {
    Reference copy = values[i];
    if (deref<&values[i]>() != expected[i] || deref<&copy>() != expected[i])
      return 2;
  }
  if (global_null_number.number != nullptr || deref<&global_null_number>() != 108)
    return 3;
  Reference *allocated = create_spec(Reference);
  *allocated = values[1];
  if (deref<allocated>() != 18) return 4;
  init_spec(Reference.void, allocated);
  if (get_spec_var_index(allocated) != 0 || deref<allocated>() != 2) return 5;
  free(allocated);
  int indices[6] = {0, get_subtype_index(Reference.number), point_index(), text_index(), real_index(), indirect_index()};
  for (int i = 0; i < 6; i++) {
    Reference *left = get_spec_ptr(Reference, indices[i]);
    for (int j = 0; j < 6; j++) {
      Reference *right = get_spec_ptr(Reference, indices[j]);
      int code = i == 2 && j == 1 ? 701 : i == 1 && j == 5 ? 702 : indices[i]*10+indices[j];
      if (pair_refs<left, right>() != code) return 6;
    }
    for (int j = 0; j < 2; j++) {
      RefMode *mode = get_spec_ptr(RefMode, j);
      RefFlag *flag = get_spec_ptr(RefFlag, j);
      if (ref_mode<left, mode>(3) != (i == 2 && j == 1 ? 803 : indices[i]*10+j+3) ||
          ref_checked<flag, left>() != (i == 4 && j == 1 ? 900 : j*10+indices[i]))
        return 7;
    }
  }
#ifdef REPORT_INDICES
  printf("%d %d %d %d %d\n", indices[1], indices[2], indices[3], indices[4], indices[5]);
#endif
  puts("open nullptr registry OK");
  return 0;
}
