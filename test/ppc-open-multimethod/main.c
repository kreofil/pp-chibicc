#include "types.h"

int puts(const char *);
int cross<MultiColor *left, MultiShape *right>(int bias) {
  return get_spec_var_index(left)*100+get_spec_var_index(right)*10+bias;
}
int repeated<MultiColor *left, MultiColor *right>(void) {
  return 1000+get_spec_var_index(left)*10+get_spec_var_index(right);
}
int repeated<MultiColor.red *left, MultiColor.red *right>(void) { return 111; }
int mixed<MultiColor *left, MultiKind *right>(void) {
  return 2000+get_spec_var_index(left)*10+get_spec_var_index(right);
}
int triple<MultiColor *left, MultiKind *middle, MultiShape *right>(void) {
  return 3000+get_spec_var_index(left)*100+get_spec_var_index(middle)*10+get_spec_var_index(right);
}

int main(void) {
  if (get_spec_size(MultiColor) != 4 || get_spec_size(MultiShape) != 4 || !check_payload())
    return 1;
  int colors[4] = {0, get_subtype_index(MultiColor.red), blue_index(), green_index()};
  int shapes[4] = {0, get_subtype_index(MultiShape.point), box_index(), circle_index()};
  for (int i = 0; i < 4; i++) {
    for (int j = 0; j < 4; j++) {
      MultiColor *left = get_spec_ptr(MultiColor, colors[i]);
      MultiColor *other = get_spec_ptr(MultiColor, colors[j]);
      MultiShape *right = get_spec_ptr(MultiShape, shapes[j]);
      int expected = i == 2 && j == 2 ? 903 : i == 3 && j == 3 ? 803 : colors[i]*100+shapes[j]*10+3;
      if (cross<left, right>(3) != expected ||
          repeated<left, other>() != (i == 1 && j == 1 ? 111 : 1000+colors[i]*10+colors[j]))
        return 2;
      for (int k = 0; k < 2; k++) {
        MultiKind *kind = get_spec_ptr(MultiKind, k);
        expected = i == 2 && k == 1 && j == 2 ? 701 : 3000+colors[i]*100+k*10+shapes[j];
        if (triple<left, kind, right>() != expected ||
            mixed<left, kind>() != (i == 2 && k == 1 ? 601 : 2000+colors[i]*10+k))
          return 3;
      }
    }
  }
  puts("open multimethod registry OK");
  return 0;
}
