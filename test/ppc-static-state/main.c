#include "types.h"

int puts(const char *);
StateChoice.second shared_choice;
StateChoice.first choices[2];
int user_started = 17;
int state_get<StateChoice *x>(void) { return 1; }

int main(void) {
  if (!state_check() || user_started != 17 || opaque_size() != 3)
    return 1;
  for (int i = 0; i < 3; i++) {
    if (opaque_ptr(i) != get_spec_ptr(StateChoice, i) ||
        get_spec_var_index(get_spec_ptr(StateChoice, i)) != i ||
        get_spec_var_index(get_spec_ptr(StateEnum, i)) != i ||
        get_spec_var_index(get_spec_ptr(StateUnion, i)) != i)
      return 2;
  }
  if (get_spec_var_index(get_spec_ptr(StatePointer, 1)) != 1 ||
      get_spec_var_index(get_spec_ptr(StateDefault, 0)) != 0 ||
      get_spec_var_index(get_spec_ptr(StateEmpty, 0)) != 0)
    return 3;
  // get_spec_ptr exposes writable tag storage; preserve that contract.
  StateEnum *p = get_spec_ptr(StateEnum, 1);
  *p = StateEnum.second;
  if (get_spec_var_index(get_spec_ptr(StateEnum, 1)) != 2)
    return 4;
  *p = StateEnum.first;
  puts("static state OK");
  return 0;
}
