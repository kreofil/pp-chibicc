#include "types.h"

// Duplicate common definitions must agree after linking.
StateChoice.second shared_choice;
StateChoice.first choices[2];
volatile StateChoice.second volatile_choice;
struct StateBox {
  int prefix;
  StateChoice.second nested[2];
  StateEnum events[2];
  StatePointer.first pointer;
  StateUnion.second value;
} state_box;

int state_check(void) {
  static StateUnion.second value;
  return get_spec_var_index(&shared_choice) == 2 &&
         get_spec_var_index(&choices[1]) == 1 &&
         get_spec_var_index(&value) == 2 &&
         state_box.prefix == 0 &&
         get_spec_var_index(&state_box.nested[1]) == 2 &&
         get_spec_var_index(&state_box.events[1]) == 0 &&
         get_spec_var_index(&state_box.pointer) == 1 &&
         get_spec_var_index(&state_box.value) == 2 &&
         get_spec_var_index(&volatile_choice) == 2;
}
