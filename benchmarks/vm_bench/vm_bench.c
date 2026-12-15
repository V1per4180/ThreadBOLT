#define _GNU_SOURCE
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

enum {
  OP_HALT = 0,
  OP_LOAD_IMM,
  OP_LOAD_REG,
  OP_STORE_REG,
  OP_ADD,
  OP_SUB,
  OP_MUL,
  OP_XOR,
  OP_AND,
  OP_OR,
  OP_SHL,
  OP_SHR,
  OP_INC,
  OP_DEC,
  OP_MOD3,
  OP_SWAP,
  OP_DUP,
  OP_DROP,
  OP_JMP,
  OP_JNZ,
  OP_JZ,
  OP_JLT,
  OP_MIX1,
  OP_MIX2,
  OP_MIX3,
  OP_MIX4,
  OP_COUNT
};

typedef struct {
  uint8_t op;
  int32_t arg;
} Insn;

__attribute__((noinline))
int64_t vm_switch(const Insn *code, int64_t *regs) {
  int64_t sp = 0, stack[64];
  size_t pc = 0;
  for (;;) {
    Insn ins = code[pc++];
    switch (ins.op) {
    case OP_HALT:
      return sp > 0 ? stack[sp - 1] : regs[0];
    case OP_LOAD_IMM:
      stack[sp++] = ins.arg;
      break;
    case OP_LOAD_REG:
      stack[sp++] = regs[ins.arg];
      break;
    case OP_STORE_REG:
      regs[ins.arg] = stack[--sp];
      break;
    case OP_ADD:
      stack[sp - 2] += stack[sp - 1];
      sp--;
      break;
    case OP_SUB:
      stack[sp - 2] -= stack[sp - 1];
      sp--;
      break;
    case OP_MUL:
      stack[sp - 2] *= stack[sp - 1];
      sp--;
      break;
    case OP_XOR:
      stack[sp - 2] ^= stack[sp - 1];
      sp--;
      break;
    case OP_AND:
      stack[sp - 2] &= stack[sp - 1];
      sp--;
      break;
    case OP_OR:
      stack[sp - 2] |= stack[sp - 1];
      sp--;
      break;
    case OP_SHL:
      stack[sp - 2] <<= (stack[sp - 1] & 31);
      sp--;
      break;
    case OP_SHR:
      stack[sp - 2] = (uint64_t)stack[sp - 2] >> (stack[sp - 1] & 31);
      sp--;
      break;
    case OP_INC:
      stack[sp - 1]++;
      break;
    case OP_DEC:
      stack[sp - 1]--;
      break;
    case OP_MOD3:
      stack[sp - 1] %= 3;
      break;
    case OP_SWAP: {
      int64_t t = stack[sp - 1];
      stack[sp - 1] = stack[sp - 2];
      stack[sp - 2] = t;
      break;
    }
    case OP_DUP:
      stack[sp] = stack[sp - 1];
      sp++;
      break;
    case OP_DROP:
      sp--;
      break;
    case OP_JMP:
      pc = (size_t)ins.arg;
      break;
    case OP_JNZ:
      if (stack[--sp] != 0)
        pc = (size_t)ins.arg;
      break;
    case OP_JZ:
      if (stack[--sp] == 0)
        pc = (size_t)ins.arg;
      break;
    case OP_JLT: {
      int64_t b = stack[--sp], a = stack[--sp];
      if (a < b)
        pc = (size_t)ins.arg;
      break;
    }
    case OP_MIX1:
      stack[sp - 1] = (stack[sp - 1] * 13 + 7) ^ 0x5a5a;
      break;
    case OP_MIX2:
      stack[sp - 1] = (stack[sp - 1] + 31) ^ (stack[sp - 1] >> 3);
      break;
    case OP_MIX3:
      stack[sp - 1] = (stack[sp - 1] * 3 - 11);
      break;
    case OP_MIX4:
      stack[sp - 1] = (stack[sp - 1] ^ 0x1234) + 5;
      break;
    default:
      return -1;
    }
  }
}

static int64_t run_main_workload(int32_t iters, int64_t seed) {
  Insn prog[] = {
      {OP_LOAD_IMM, iters}, {OP_STORE_REG, 0},
      {OP_LOAD_IMM, (int32_t)seed}, {OP_STORE_REG, 1},
      // pc = 4 (loop start): exercises 15+ opcodes evenly
      {OP_LOAD_REG, 1}, {OP_MIX1, 0}, {OP_LOAD_REG, 0}, {OP_MIX2, 0},
      {OP_ADD, 0}, {OP_DUP, 0}, {OP_MIX3, 0}, {OP_XOR, 0},
      {OP_LOAD_IMM, 7}, {OP_SHL, 0}, {OP_LOAD_REG, 1}, {OP_MIX4, 0},
      {OP_XOR, 0}, {OP_LOAD_IMM, 0x7fffffff}, {OP_AND, 0},
      {OP_LOAD_IMM, 3}, {OP_SUB, 0}, {OP_LOAD_IMM, 5}, {OP_MUL, 0},
      {OP_STORE_REG, 1},
      {OP_LOAD_REG, 0}, {OP_DEC, 0}, {OP_DUP, 0}, {OP_STORE_REG, 0},
      {OP_JNZ, 4},
      {OP_LOAD_REG, 1}, {OP_HALT, 0}
  };
  int64_t regs[8] = {0};
  return vm_switch(prog, regs);
}

static int64_t run_cold_workload(void) {
  // Exercises opcodes intentionally absent from train/test:
  // OP_OR, OP_SHR, OP_INC, OP_MOD3, OP_SWAP, OP_DROP, OP_JZ, OP_JLT, OP_JMP, default
  Insn cold_prog[] = {
      {OP_LOAD_IMM, 100}, {OP_LOAD_IMM, 5}, {OP_SWAP, 0},
      {OP_OR, 0}, {OP_INC, 0}, {OP_LOAD_IMM, 2}, {OP_SHR, 0},
      {OP_MOD3, 0}, {OP_DUP, 0}, {OP_DROP, 0},
      {OP_LOAD_IMM, 0}, {OP_JZ, 13},
      {OP_HALT, 0},
      {OP_LOAD_IMM, 10}, {OP_LOAD_IMM, 20}, {OP_JLT, 17},
      {OP_HALT, 0},
      {OP_LOAD_IMM, 999}, {OP_JMP, 20},
      {OP_LOAD_IMM, 0},
      {OP_HALT, 0}
  };
  Insn bad_prog[] = {{250, 0}, {OP_HALT, 0}};
  int64_t regs1[8] = {0}, regs2[8] = {0};
  int64_t r1 = vm_switch(cold_prog, regs1);
  int64_t r2 = vm_switch(bad_prog, regs2);
  return (r1 * 31) ^ r2;
}

int main(int argc, char **argv) {
  const char *mode = (argc > 1) ? argv[1] : "test";
  if (strcmp(mode, "train") == 0) {
    int64_t out = run_main_workload(1000000, 12345);
    printf("CHECKSUM=%lld\n", (long long)out);
  } else if (strcmp(mode, "cold") == 0) {
    int64_t out = run_cold_workload();
    printf("CHECKSUM=%lld\n", (long long)out);
  } else {
    int64_t out = 0;
    for (int r = 0; r < 6; r++) {
      out = (out * 1315423911ULL) ^ run_main_workload(5000000, 54321 + r * 97);
    }
    printf("CHECKSUM=%lld\n", (long long)out);
  }
  return 0;
}
