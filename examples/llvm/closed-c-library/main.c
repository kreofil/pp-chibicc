#include "native.h"
#include <stdio.h>

typedef struct Request {} enum { ready } const Request;

int evaluate<Request *request>(int value) = 0;
int evaluate<Request *request>(int value) { return 0; }

static int callback(int value) { return value + host_bias; }

int evaluate<Request.ready *request>(int value) {
  HostPair pair = host_pair(value, 2.5);
  return pair.total == value + host_bias && pair.scaled == value * 2.5 &&
         host_apply(callback, value) == value + host_bias + 1;
}

int main(void) {
  if (host_bias != 7) return 1;
  host_bias = 9;
  for (int i = 0; i < get_spec_size(Request); i++) {
    Request *request = get_spec_ptr(Request, i);
    if (evaluate<request>(6) != (i == 1)) return 2;
  }
  puts("closed C library OK");
  return 0;
}
