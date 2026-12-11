struct RequiredLeft;
struct RequiredRight;
int required_pair<struct RequiredLeft *left, struct RequiredRight *right>(void) = 0;

int required_opaque_call(struct RequiredLeft *left, struct RequiredRight *right) {
  return required_pair<left, right>();
}
