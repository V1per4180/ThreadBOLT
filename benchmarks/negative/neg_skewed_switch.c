#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

__attribute__((noinline))
uint64_t skewed_switch(const uint8_t *ops, size_t n) {
  uint64_t acc = 0x123456789abcdef0ULL;
  for (size_t i = 0; i < n; i++) {
    switch (ops[i]) {
    case 0: acc += 3; break;
    case 1: acc ^= 0x11; break;
    case 2: acc *= 3; break;
    case 3: acc += 17; break;
    case 4: acc ^= (acc >> 3); break;
    case 5: acc -= 9; break;
    case 6: acc += 29; break;
    case 7: acc ^= 0x55; break;
    case 8: acc += 41; break;
    case 9: acc ^= (acc << 2); break;
    case 10: acc -= 13; break;
    case 11: acc += 71; break;
    case 12: acc ^= 0x99; break;
    case 13: acc += 83; break;
    case 14: acc -= 31; break;
    case 15: acc ^= 0xaa; break;
    default: acc += 1; break;
    }
  }
  return acc;
}

int main(int argc, char **argv) {
  const char *mode = (argc > 1) ? argv[1] : "test";
  size_t n = (strcmp(mode, "train") == 0) ? 10000000 : 120000000;
  uint32_t x = (strcmp(mode, "train") == 0) ? 11111U : 99999U;

  const size_t BUF_N = 1 << 20;
  uint8_t *ops = malloc(BUF_N);
  for (size_t i = 0; i < BUF_N; i++) {
    x = x * 1664525U + 1013904223U;
    uint32_t p = (x >> 24) % 100;
    // 95% case 0, remaining 5% across cases 1..15 -> ICP target, TD must skip
    ops[i] = (p < 95) ? 0 : (uint8_t)(1 + (p % 15));
  }

  uint64_t sum = 0;
  size_t rem = n;
  while (rem > 0) {
    size_t chunk = rem > BUF_N ? BUF_N : rem;
    sum ^= skewed_switch(ops, chunk);
    rem -= chunk;
  }
  printf("CHECKSUM=%llu\n", (unsigned long long)sum);
  free(ops);
  return 0;
}
