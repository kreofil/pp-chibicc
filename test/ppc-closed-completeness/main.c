#include "types.h"

int main(void) {
  RequiredLeft.one left;
  RequiredRight right = RequiredRight.two;
  return required_pair<&left, &right>() != 12;
}
