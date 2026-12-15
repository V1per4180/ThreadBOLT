#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJ_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
WORK_DIR="${WORK_DIR:-$HOME/llvm-bolt-proj/work}"
BIN_DIR="$WORK_DIR/bin"
LUA_BUILD_DIR="$WORK_DIR/lua-5.4.7"

mkdir -p "$BIN_DIR"

COMMON_CFLAGS="-O2 -no-pie -fno-pic -fcf-protection=none -fno-reorder-blocks-and-partition"
COMMON_LDFLAGS="-no-pie -Wl,--emit-relocs -Wl,-znow"

# Build Lua 5.4.7 with computed-goto disabled (-DLUA_USE_JUMPTABLE=0)
if [ ! -d "$LUA_BUILD_DIR/src" ]; then
  mkdir -p "$WORK_DIR"
  tar -xzf "$PROJ_DIR/benchmarks/lua/lua-5.4.7.tar.gz" -C "$WORK_DIR"
fi
make -C "$LUA_BUILD_DIR" clean >/dev/null 2>&1 || true
make -C "$LUA_BUILD_DIR" -j"$(nproc)" posix \
  MYCFLAGS="$COMMON_CFLAGS -DLUA_USE_JUMPTABLE=0" \
  MYLDFLAGS="$COMMON_LDFLAGS" >/dev/null
cp "$LUA_BUILD_DIR/src/lua" "$BIN_DIR/lua"

# Build 5 C benchmarks
gcc $COMMON_CFLAGS $COMMON_LDFLAGS "$PROJ_DIR/benchmarks/vm_bench/vm_bench.c" -o "$BIN_DIR/vm_bench"
gcc $COMMON_CFLAGS $COMMON_LDFLAGS "$PROJ_DIR/benchmarks/fsm_bench/fsm_bench.c" -o "$BIN_DIR/fsm_bench"
gcc $COMMON_CFLAGS $COMMON_LDFLAGS "$PROJ_DIR/benchmarks/negative/neg_matmul.c" -o "$BIN_DIR/neg_matmul"
gcc $COMMON_CFLAGS $COMMON_LDFLAGS "$PROJ_DIR/benchmarks/negative/neg_gather.c" -o "$BIN_DIR/neg_gather"
gcc $COMMON_CFLAGS $COMMON_LDFLAGS "$PROJ_DIR/benchmarks/negative/neg_skewed_switch.c" -o "$BIN_DIR/neg_skewed_switch"

echo "Built all 6 benchmarks in $BIN_DIR:"
ls -lh "$BIN_DIR"
