#include "test.h"

int main() {
#line 500 "foo"
  ASSERT(500, __LINE__);
  ASSERT(0, strcmp(__FILE__, "foo"));

#line 800 "bar"
  ASSERT(800, __LINE__);
  ASSERT(0, strcmp(__FILE__, "bar"));

#line 1
  ASSERT(1, __LINE__);

# 200 "xyz" 2 3
  ASSERT(200, __LINE__);
  ASSERT(0, strcmp(__FILE__, "xyz"));

#if 1
#define MARKER_LINE 310
#line MARKER_LINE "nested"
  ASSERT(310, __LINE__);
  ASSERT(0, strcmp(__FILE__, "nested"));
#if 1
# 420 "inner"
  ASSERT(420, __LINE__);
#endif
#endif

#define LOCATION_VALUE 99
#define LOCATION_ALIAS LOCATION_VALUE
#define LOCATION_CALL(x) ((x) + LOCATION_ALIAS)
#line 4 "macro-low"
  ASSERT(99, LOCATION_VALUE);
  ASSERT(100, LOCATION_CALL(1));
  ASSERT(6, __LINE__);
#line 1 "macro-again"
  int macro_line = __LINE__;
  ASSERT(1, macro_line);

  printf("OK\n");
  return 0;
}
