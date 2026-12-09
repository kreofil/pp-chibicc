#include "types.h"

int required_pair<RequiredLeft.origin *left, RequiredRight.void *right>(void) { return 0; }
int required_pair<RequiredLeft.origin *left, RequiredRight.one *right>(void) { return 1; }
int required_pair<RequiredLeft.origin *left, RequiredRight.two *right>(void) { return 2; }
int required_pair<RequiredLeft.one *left, RequiredRight.void *right>(void) { return 10; }
int required_pair<RequiredLeft.one *left, RequiredRight.one *right>(void) { return 11; }
int required_pair<RequiredLeft.one *left, RequiredRight.two *right>(void) { return 12; }
