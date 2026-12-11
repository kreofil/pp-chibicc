#include "types.h"

int puts(const char *);
#ifdef REPORT_INDICES
int printf(const char *, ...);
#endif
int color<OpenColor.void *x>(void) { return 0; }
int color<OpenColor.red *x>(void) { return 10; }
int shape<OpenShape.void *x>(void) { return 0; }
int shape<OpenShape.point *x>(void) { return 10; }

int main(void) {
  if (get_spec_size(OpenColor) != 4 || get_spec_size(OpenShape) != 4 || !check_payloads())
    return 1;
  int colors[4] = {0, get_subtype_index(OpenColor.red), blue_index(), green_index()};
  int shapes[4] = {0, get_subtype_index(OpenShape.point), box_index(), circle_index()};
  for (int i = 0; i < 4; i++) {
    if (color<get_spec_ptr(OpenColor, colors[i])>() != i*10 ||
        shape<get_spec_ptr(OpenShape, shapes[i])>() != i*10)
      return 2;
  }
  if (shape<box_ptr()>() != 20 || shape<circle_ptr()>() != 30)
    return 3;
#ifdef REPORT_INDICES
  printf("%d %d %d %d %d %d\n", colors[1], colors[2], colors[3], shapes[1], shapes[2], shapes[3]);
#endif
  puts("open static registry OK");
  return 0;
}
