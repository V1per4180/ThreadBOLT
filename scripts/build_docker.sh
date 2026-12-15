#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJ_DIR="$(cd "$SCRIPT_DIR/.." && pwd)"
BUILD_DIR="${BUILD_DIR:-$HOME/llvm-bolt-proj/build}"
WORK_DIR="${WORK_DIR:-$HOME/llvm-bolt-proj/work}"
CTX_DIR="${CTX_DIR:-$HOME/llvm-bolt-proj/docker_ctx}"
IMAGE_NAME="${IMAGE_NAME:-bolt-threaded-dispatch:latest}"

rm -rf "$CTX_DIR"
mkdir -p "$CTX_DIR"/{bin,lib,benchmarks/lua,benchmarks/vm_bench,benchmarks/fsm_bench,benchmarks/negative,scripts}

cp "$BUILD_DIR/bin/llvm-bolt" "$CTX_DIR/bin/llvm-bolt"
cp "$BUILD_DIR/bin/merge-fdata" "$CTX_DIR/bin/merge-fdata"
strip "$CTX_DIR/bin/llvm-bolt" "$CTX_DIR/bin/merge-fdata"

cp "$BUILD_DIR/lib/libbolt_rt_instr.a" "$CTX_DIR/lib/libbolt_rt_instr.a"
cp "$BUILD_DIR/lib/libbolt_rt_hugify.a" "$CTX_DIR/lib/libbolt_rt_hugify.a"

cp "$PROJ_DIR/benchmarks/lua/"{train.lua,test.lua,cold_check.lua,lua-5.4.7.tar.gz} "$CTX_DIR/benchmarks/lua/"
cp "$WORK_DIR/bin/lua" "$CTX_DIR/benchmarks/lua/lua"

cp "$PROJ_DIR/benchmarks/vm_bench/vm_bench.c" "$CTX_DIR/benchmarks/vm_bench/"
cp "$WORK_DIR/bin/vm_bench" "$CTX_DIR/benchmarks/vm_bench/vm_bench"

cp "$PROJ_DIR/benchmarks/fsm_bench/fsm_bench.c" "$CTX_DIR/benchmarks/fsm_bench/"
cp "$WORK_DIR/bin/fsm_bench" "$CTX_DIR/benchmarks/fsm_bench/fsm_bench"

for n in neg_matmul neg_gather neg_skewed_switch; do
  cp "$PROJ_DIR/benchmarks/negative/$n.c" "$CTX_DIR/benchmarks/negative/"
  cp "$WORK_DIR/bin/$n" "$CTX_DIR/benchmarks/negative/$n"
done

cp "$PROJ_DIR/scripts/run_all.sh" "$CTX_DIR/scripts/run_all.sh"
cp "$PROJ_DIR/scripts/container_eval.py" "$CTX_DIR/scripts/container_eval.py"
cp "$PROJ_DIR/docker/Dockerfile" "$CTX_DIR/Dockerfile"
cp "$PROJ_DIR/docker/README.md" "$CTX_DIR/README.md"
sed -i 's/\r$//' "$CTX_DIR/scripts/"* "$CTX_DIR/Dockerfile" "$CTX_DIR/README.md"
chmod +x "$CTX_DIR/scripts/"* "$CTX_DIR/bin/"*

docker build --network=host -t "$IMAGE_NAME" "$CTX_DIR"
docker images "$IMAGE_NAME"
