#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define N 384

__attribute__((noinline))
uint64_t matmul_kernel(const uint64_t *A, const uint64_t *B, uint64_t *C,
                       size_t n) {
  for (size_t i = 0; i < n; i++) {
    for (size_t k = 0; k < n; k++) {
      uint64_t aik = A[i * n + k];
      for (size_t j = 0; j < n; j++) {
        C[i * n + j] += aik * B[k * n + j];
      }
    }
  }
  uint64_t sum = 0;
  for (size_t i = 0; i < n * n; i++)
    sum ^= C[i] + i;
  return sum;
}

int main(int argc, char **argv) {
  const char *mode = (argc > 1) ? argv[1] : "test";
  int reps = (strcmp(mode, "train") == 0) ? 2 : 12;
  uint64_t seed = (strcmp(mode, "train") == 0) ? 17 : 91;

  uint64_t *A = malloc((size_t)N * N * sizeof(uint64_t));
  uint64_t *B = malloc((size_t)N * N * sizeof(uint64_t));
  uint64_t *C = calloc((size_t)N * N, sizeof(uint64_t));

  for (size_t i = 0; i < (size_t)N * N; i++) {
    A[i] = (i * 131 + seed) & 0xffff;
    B[i] = (i * 257 + seed * 3) & 0xffff;
  }

  uint64_t acc = 0;
  for (int r = 0; r < reps; r++) {
    acc ^= matmul_kernel(A, B, C, N);
  }
  printf("CHECKSUM=%llu\n", (unsigned long long)acc);
  free(A);
  free(B);
  free(C);
  return 0;
}
