struct RegistryLeft;
struct RegistryRight;
int registry_combine<struct RegistryLeft *a, struct RegistryRight *b>(int x) = 0;

int registry_from_opaque(struct RegistryLeft *a, struct RegistryRight *b, int x) {
  return registry_combine<a, b>(x);
}
