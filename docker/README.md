# LLVM BOLT `--threaded-dispatch` Reproducibility Container

This container packages the modified mainline `llvm-bolt` (`--threaded-dispatch`), BOLT runtime instrumentation libraries (`lib/libbolt_rt_instr.a`, `lib/libbolt_rt_hugify.a`), 6 benchmark workloads (3 positive dispatch-bound workloads + 3 negative zero-regression workloads), and automated evaluation scripts.

## Directory Layout

- `/workspace/bin/llvm-bolt`: Stripped `llvm-bolt` with `--threaded-dispatch`
- `/workspace/bin/merge-fdata`: Stripped `merge-fdata`
- `/workspace/lib/libbolt_rt_*.a`: Runtime libraries required by `llvm-bolt --instrument`
- `/workspace/benchmarks/`: Lua 5.4.7 (`-DLUA_USE_JUMPTABLE=0`), `vm_bench`, `fsm_bench`, and 3 negative benchmarks (`neg_matmul`, `neg_gather`, `neg_skewed_switch`)
- `/workspace/scripts/run_all.sh`: End-to-end automated pipeline (instrumentation -> profile collection -> `BOLT-Default` vs `BOLT-TD` -> correctness & cold-path checks -> performance summary)

## Quick Run

```bash
docker run --rm bolt-threaded-dispatch
```

## Expected Behavior

1. Positive workloads (`lua`, `vm_bench`, `fsm_bench`) duplicate hot dispatch chains into predecessors, reduce dynamic unconditional jumps by ~83–97%, and achieve significant speedups over `BOLT-Default` while preserving 100% identical outputs (including cold-path checks).
2. Negative workloads (`neg_matmul`, `neg_gather`, `neg_skewed_switch`) report `0` duplicated hubs/predecessors and zero performance/code-size regression.
