#ifndef CLOSED_C_LIBRARY_NATIVE_H
#define CLOSED_C_LIBRARY_NATIVE_H

typedef struct HostPair {
  long total;
  double scaled;
} HostPair;

extern int host_bias;
HostPair host_pair(long value, double factor);
int host_apply(int (*callback)(int), int value);

#endif
