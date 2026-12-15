#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

__attribute__((noinline))
uint64_t gather_kernel(const uint64_t *arr, const uint32_t *idx, size_t n) {
  uint64_t sum = 0;
  for (size_t i = 0; i < n; i++) {
    sum += arr[idx[i]];
    sum ^= (sum >> 13);
  }
  return sum;
}

int main(int argc, char **argv) {
  const char *mode = (argc > 1) ? argv[1] : "test";
  const size_t ARR_N = 8 * 1024 * 1024; // 64 MiB (exceeds LLC)
  const size_t IDX_N = (strcmp(mode, "train") == 0) ? 2000000 : 12000000;
  uint32_t x = (strcmp(mode, "train") == 0) ? 0x12345678U : 0x87654321U;

  uint64_t *arr = malloc(ARR_N * sizeof(uint64_t));
  uint32_t *idx = malloc(IDX_N * sizeof(uint32_t));
  for (size_t i = 0; i < ARR_N; i++)
    arr[i] = (uint64_t)(i * 0x9e3779b97f4a7c15ULL);
  for (size_t i = 0; i < IDX_N; i++) {
    x = x * 1664525U + 1013904223U;
    idx[i] = x & (ARR_N - 1);
  }

  uint64_t out = gather_kernel(arr, idx, IDX_N);
  printf("CHECKSUM=%llu\n", (unsigned long long)out);
  free(arr);
  free(idx);
  return 0;
}
