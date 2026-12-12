#include <stdio.h>
#include <stdarg.h>

typedef struct Scanned {} case { int value; } const Scanned;
int scanned_value<Scanned *x>(void) { return -1; }
int scanned_value<Scanned.value *x>(void) { return x->value; }

static int scan_input(char *format, ...) {
  va_list args;
  va_start(args, format);
  int result = vscanf(format, args);
  va_end(args);
  return result;
}

static int scan_file(FILE *file, char *format, ...) {
  va_list args;
  va_start(args, format);
  int result = vfscanf(file, format, args);
  va_end(args);
  return result;
}

static int scan_string(char *text, char *format, ...) {
  va_list args;
  va_start(args, format);
  int result = vsscanf(text, format, args);
  va_end(args);
  return result;
}

int main(int argc, char **argv) {
  if (argc != 2)
    return 1;
  FILE *file = fopen(argv[1], "r");
  if (!file)
    return 2;
  int a, b, c, d, e, f, extra = 99;
  if (scanf("%d", &a) != 1 || scan_input("%d", &b) != 1 ||
      fscanf(file, "%d", &c) != 1 || scan_file(file, "%d", &d) != 1 ||
      sscanf("5", "%d", &e) != 1 || scan_string("6", "%d", &f) != 1 ||
      fscanf(file, "%d", &extra) != EOF || extra != 99)
    return 3;
  fclose(file);
  Scanned.value value;
  value.value = a+b+c+d+e+f;
  if (scanned_value<&value>() != 21)
    return 4;
  puts("scanf family OK");
  return 0;
}
