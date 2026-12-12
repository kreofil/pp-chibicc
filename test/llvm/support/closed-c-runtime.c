#include <stdio.h>
#include <unistd.h>

extern int optind;
typedef struct RuntimeValue {} case { int value; } const RuntimeValue;
int runtime_value<RuntimeValue *x>(void) { return -1; }
int runtime_value<RuntimeValue.value *x>(void) { return x->value; }

int main(void) {
  optind = 7;
  RuntimeValue.value value;
  value.value = getppid() > 0 ? optind : 0;
  if (runtime_value<&value>() != 7)
    return 1;
  puts("closed C runtime OK");
  return 0;
}
