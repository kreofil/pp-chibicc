#include "types.h"

int puts(const char *);
int required_opaque_call(RequiredLeft *left, RequiredRight *right);

int main(void) {
  for (int i = 0; i < get_spec_size(RequiredLeft); i++)
    for (int j = 0; j < get_spec_size(RequiredRight); j++)
      if (required_opaque_call(get_spec_ptr(RequiredLeft, i), get_spec_ptr(RequiredRight, j)) != i*10+j)
        return 1;
  puts("opaque registry OK");
  return 0;
}
