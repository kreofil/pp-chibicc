#include "native.h"

int host_bias = 7;

HostPair host_pair(long value, double factor) {
  return (HostPair){value + host_bias, value * factor};
}

int host_apply(int (*callback)(int), int value) {
  return callback(value) + 1;
}
