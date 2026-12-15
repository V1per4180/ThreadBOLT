#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum {
  ST_IDLE = 0,
  ST_PRE1,
  ST_PRE2,
  ST_VER,
  ST_FLAGS,
  ST_LEN_HI,
  ST_LEN_LO,
  ST_TYPE_0,
  ST_TYPE_1,
  ST_TYPE_2,
  ST_TYPE_3,
  ST_TYPE_4,
  ST_TYPE_5,
  ST_TYPE_6,
  ST_TYPE_7,
  ST_PAY_A,
  ST_PAY_B,
  ST_PAY_C,
  ST_PAY_D,
  ST_ESC,
  ST_KEY,
  ST_VAL,
  ST_NUM_DEC,
  ST_NUM_HEX,
  ST_CRC0,
  ST_CRC1,
  ST_CRC2,
  ST_CRC3,
  ST_TRL0,
  ST_TRL1,
  ST_ACK,
  ST_ERR,
  ST_COUNT
};

__attribute__((noinline))
uint64_t run_fsm(const uint8_t *stream, size_t n, uint32_t init_state) {
  uint32_t state = init_state;
  uint64_t acc = 0x9e3779b97f4a7c15ULL;
  uint32_t len = 0;
  for (size_t i = 0; i < n; i++) {
    uint8_t b = stream[i];
    switch (state) {
    case ST_IDLE:
      acc ^= (uint64_t)b + 11;
      state = (b & 1) ? ST_PRE1 : ST_TYPE_0;
      break;
    case ST_PRE1:
      acc += b * 3;
      state = ST_PRE2;
      break;
    case ST_PRE2:
      acc ^= (acc << 5) ^ b;
      state = ST_VER;
      break;
    case ST_VER:
      acc += (b & 0xf) + 17;
      state = ST_FLAGS;
      break;
    case ST_FLAGS:
      acc ^= (uint64_t)b << 8;
      state = (b & 2) ? ST_LEN_HI : ST_LEN_LO;
      break;
    case ST_LEN_HI:
      len = ((uint32_t)b << 4);
      acc += len;
      state = ST_LEN_LO;
      break;
    case ST_LEN_LO:
      len = (len + b) & 31;
      acc ^= len;
      state = ST_TYPE_0 + (b & 7);
      break;
    case ST_TYPE_0:
      acc += b * 7 + 1;
      state = ST_PAY_A;
      break;
    case ST_TYPE_1:
      acc ^= b * 13 + 3;
      state = ST_PAY_B;
      break;
    case ST_TYPE_2:
      acc += (b ^ 0x55) * 5;
      state = ST_PAY_C;
      break;
    case ST_TYPE_3:
      acc ^= (b + 19) * 11;
      state = ST_PAY_D;
      break;
    case ST_TYPE_4:
      acc += (b << 3) ^ 0x33;
      state = ST_KEY;
      break;
    case ST_TYPE_5:
      acc ^= (b << 2) + 29;
      state = ST_NUM_DEC;
      break;
    case ST_TYPE_6:
      acc += (b & 0x7f) * 17;
      state = ST_NUM_HEX;
      break;
    case ST_TYPE_7:
      acc ^= b * 23 + 7;
      state = ST_ESC;
      break;
    case ST_PAY_A:
      acc = (acc * 31) ^ b;
      state = (b & 4) ? ST_PAY_B : ST_CRC0;
      break;
    case ST_PAY_B:
      acc = (acc + b) * 17;
      state = (b & 8) ? ST_PAY_C : ST_CRC0;
      break;
    case ST_PAY_C:
      acc ^= (acc >> 7) + b;
      state = ST_PAY_D;
      break;
    case ST_PAY_D:
      acc += (b ^ 0xa5) * 9;
      state = ST_CRC0;
      break;
    case ST_ESC:
      acc ^= (uint64_t)(b ^ 0xff) << 4;
      state = ST_KEY;
      break;
    case ST_KEY:
      acc += b * 19;
      state = ST_VAL;
      break;
    case ST_VAL:
      acc ^= (acc << 3) + b;
      state = (b & 1) ? ST_NUM_DEC : ST_CRC0;
      break;
    case ST_NUM_DEC:
      acc += (b % 10) * 41;
      state = ST_NUM_HEX;
      break;
    case ST_NUM_HEX:
      acc ^= (b & 0xf) * 53;
      state = ST_CRC0;
      break;
    case ST_CRC0:
      acc += b * 3 + 101;
      state = ST_CRC1;
      break;
    case ST_CRC1:
      acc ^= (acc >> 5) + b;
      state = ST_CRC2;
      break;
    case ST_CRC2:
      acc += b * 13 + 7;
      state = ST_CRC3;
      break;
    case ST_CRC3:
      acc ^= b * 29;
      state = ST_TRL0;
      break;
    case ST_TRL0:
      acc += (b ^ 0x11) * 3;
      state = ST_TRL1;
      break;
    case ST_TRL1:
      acc ^= (acc << 1) ^ b;
      state = ST_ACK;
      break;
    case ST_ACK:
      acc += 0x12345 + b;
      state = ST_IDLE;
      break;
    case ST_ERR:
      acc ^= 0xdeadbeefULL + b;
      state = ST_IDLE;
      break;
    default:
      acc += 0xfeedfaceULL;
      state = ST_IDLE;
      break;
    }
  }
  return acc ^ state;
}

int main(int argc, char **argv) {
  const char *mode = (argc > 1) ? argv[1] : "test";
  if (strcmp(mode, "cold") == 0) {
    uint8_t buf[64];
    for (size_t i = 0; i < sizeof(buf); i++)
      buf[i] = (uint8_t)(i * 17 + 3);
    uint64_t r1 = run_fsm(buf, sizeof(buf), ST_ERR);
    uint64_t r2 = run_fsm(buf, sizeof(buf), 99);
    printf("CHECKSUM=%llu\n", (unsigned long long)(r1 ^ r2));
    return 0;
  }

  size_t n = (strcmp(mode, "train") == 0) ? 10000000 : 120000000;
  uint32_t seed = (strcmp(mode, "train") == 0) ? 0x13572468U : 0x9abcdef1U;

  const size_t BUF_N = 1 << 20; // 1 MiB cyclic buffer
  uint8_t *buf = malloc(BUF_N);
  uint32_t x = seed;
  for (size_t i = 0; i < BUF_N; i++) {
    x = x * 1664525U + 1013904223U;
    buf[i] = (uint8_t)(x >> 24);
  }

  uint64_t sum = 0;
  size_t rem = n;
  while (rem > 0) {
    size_t chunk = rem > BUF_N ? BUF_N : rem;
    sum ^= run_fsm(buf, chunk, ST_IDLE);
    rem -= chunk;
  }
  printf("CHECKSUM=%llu\n", (unsigned long long)sum);
  free(buf);
  return 0;
}
