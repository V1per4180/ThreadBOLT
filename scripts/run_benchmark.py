#!/usr/bin/env python3
"""
Benchmark harness for LLVM BOLT --threaded-dispatch evaluation.
Runs Base, --instrument profile collection, BOLT-Default, and optionally BOLT-TD.
All timing runs are pinned to core 0 (taskset -c 0) with 1 warmup + 5 measured runs.
"""

import argparse
import csv
import json
import os
import statistics
import subprocess
import time
from pathlib import Path

DEFAULT_BOLT = os.path.expanduser("~/llvm-bolt-proj/build/bin/llvm-bolt")
DEFAULT_WORK = os.path.expanduser("~/llvm-bolt-proj/work")
PROJ_DIR = Path(__file__).resolve().parent.parent


def run_cmd(cmd, capture=True, check=True, cwd=None):
    res = subprocess.run(
        cmd,
        cwd=cwd,
        stdout=subprocess.PIPE if capture else None,
        stderr=subprocess.STDOUT if capture else None,
        text=True,
    )
    if check and res.returncode != 0:
        raise RuntimeError(
            f"Command failed ({res.returncode}): {' '.join(cmd)}\n{res.stdout or ''}"
        )
    return res


def measure_binary(bin_path, args, warmup=1, runs=5, core=0):
    cmd = ["taskset", "-c", str(core), str(bin_path)] + args
    expected_out = None
    for _ in range(warmup):
        res = run_cmd(cmd)
        out = res.stdout.strip()
        if expected_out is None:
            expected_out = out
        elif out != expected_out:
            raise AssertionError(
                f"Non-deterministic output in warmup for {cmd}: {out!r} vs {expected_out!r}"
            )

    times_ms = []
    for _ in range(runs):
        t0 = time.perf_counter()
        res = run_cmd(cmd)
        t1 = time.perf_counter()
        out = res.stdout.strip()
        if out != expected_out:
            raise AssertionError(
                f"Non-deterministic output for {cmd}: {out!r} vs {expected_out!r}"
            )
        times_ms.append((t1 - t0) * 1000.0)

    return {
        "output": expected_out,
        "times_ms": times_ms,
        "median_ms": statistics.median(times_ms),
        "mean_ms": statistics.mean(times_ms),
        "stdev_ms": statistics.stdev(times_ms) if len(times_ms) > 1 else 0.0,
    }


def get_benchmarks():
    lua_dir = PROJ_DIR / "benchmarks" / "lua"
    return [
        {
            "name": "lua",
            "category": "Positive (Interpreter)",
            "bin_name": "lua",
            "train_args": [str(lua_dir / "train.lua")],
            "test_args": [str(lua_dir / "test.lua")],
            "cold_args": [str(lua_dir / "cold_check.lua")],
        },
        {
            "name": "vm_bench",
            "category": "Positive (Bytecode VM)",
            "bin_name": "vm_bench",
            "train_args": ["train"],
            "test_args": ["test"],
            "cold_args": ["cold"],
        },
        {
            "name": "fsm_bench",
            "category": "Positive (32-state FSM)",
            "bin_name": "fsm_bench",
            "train_args": ["train"],
            "test_args": ["test"],
            "cold_args": ["cold"],
        },
        {
            "name": "neg_matmul",
            "category": "Negative (Compute-bound)",
            "bin_name": "neg_matmul",
            "train_args": ["train"],
            "test_args": ["test"],
            "cold_args": None,
        },
        {
            "name": "neg_gather",
            "category": "Negative (Memory-bound)",
            "bin_name": "neg_gather",
            "train_args": ["train"],
            "test_args": ["test"],
            "cold_args": None,
        },
        {
            "name": "neg_skewed_switch",
            "category": "Negative (95%-skewed switch)",
            "bin_name": "neg_skewed_switch",
            "train_args": ["train"],
            "test_args": ["test"],
            "cold_args": None,
        },
    ]


def text_size_bytes(bin_path):
    res = run_cmd(["size", str(bin_path)])
    lines = res.stdout.strip().splitlines()
    if len(lines) >= 2:
        parts = lines[1].split()
        return int(parts[0])
    return 0


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--bolt", default=DEFAULT_BOLT)
    parser.add_argument("--work", default=DEFAULT_WORK)
    parser.add_argument("--mode", choices=["baseline", "compare"], default="baseline")
    parser.add_argument("--runs", type=int, default=5)
    parser.add_argument("--warmup", type=int, default=1)
    parser.add_argument("--core", type=int, default=0)
    parser.add_argument("--extra-td-flags", nargs="*", default=[])
    parser.add_argument("--out-prefix", default="results/baseline")
    args = parser.parse_args()

    work_dir = Path(args.work)
    bin_dir = work_dir / "bin"
    fdata_dir = work_dir / "fdata"
    opt_dir = work_dir / "opt"
    fdata_dir.mkdir(parents=True, exist_ok=True)
    opt_dir.mkdir(parents=True, exist_ok=True)

    out_prefix = PROJ_DIR / args.out_prefix
    out_prefix.parent.mkdir(parents=True, exist_ok=True)

    bolt_default_flags = [
        "-reorder-blocks=ext-tsp",
        "-reorder-functions=cdsort",
        "-split-functions",
        "-icp=all",
        "-dyno-stats",
    ]

    rows = []
    for b in get_benchmarks():
        name = b["name"]
        base_bin = bin_dir / b["bin_name"]
        inst_bin = opt_dir / f"{name}.inst"
        fdata_file = fdata_dir / f"{name}.fdata"
        bolt_def_bin = opt_dir / f"{name}.bolt_default"
        bolt_td_bin = opt_dir / f"{name}.bolt_td"

        print(f"\n=== [{name}] ({b['category']}) ===")
        base_res = measure_binary(
            base_bin, b["test_args"], warmup=args.warmup, runs=args.runs, core=args.core
        )
        print(
            f"  Base        : {base_res['median_ms']:8.2f} ms "
            f"(mean={base_res['mean_ms']:.2f}, stdev={base_res['stdev_ms']:.2f}) | {base_res['output']}"
        )

        # Instrument & collect profile
        if fdata_file.exists():
            fdata_file.unlink()
        run_cmd(
            [
                args.bolt,
                str(base_bin),
                "-instrument",
                f"--instrumentation-file={fdata_file}",
                "-o",
                str(inst_bin),
            ]
        )
        run_cmd(["taskset", "-c", str(args.core), str(inst_bin)] + b["train_args"])
        if not fdata_file.exists() or fdata_file.stat().st_size == 0:
            raise RuntimeError(f"Empty fdata generated for {name}: {fdata_file}")

        # BOLT-Default
        def_log = run_cmd(
            [args.bolt, str(base_bin), f"-data={fdata_file}"]
            + bolt_default_flags
            + ["-o", str(bolt_def_bin)]
        ).stdout
        (opt_dir / f"{name}.bolt_default.log").write_text(def_log)
        def_res = measure_binary(
            bolt_def_bin,
            b["test_args"],
            warmup=args.warmup,
            runs=args.runs,
            core=args.core,
        )
        if def_res["output"] != base_res["output"]:
            raise AssertionError(
                f"[{name}] BOLT-Default output mismatch: {def_res['output']} vs {base_res['output']}"
            )
        speedup_def = base_res["median_ms"] / def_res["median_ms"]
        print(
            f"  BOLT-Default: {def_res['median_ms']:8.2f} ms "
            f"({speedup_def:.3f}x vs Base, mean={def_res['mean_ms']:.2f}, stdev={def_res['stdev_ms']:.2f}) | OK"
        )

        row = {
            "name": name,
            "category": b["category"],
            "base_median_ms": round(base_res["median_ms"], 3),
            "base_mean_ms": round(base_res["mean_ms"], 3),
            "base_stdev_ms": round(base_res["stdev_ms"], 3),
            "bolt_def_median_ms": round(def_res["median_ms"], 3),
            "bolt_def_mean_ms": round(def_res["mean_ms"], 3),
            "bolt_def_stdev_ms": round(def_res["stdev_ms"], 3),
            "def_vs_base_speedup": round(speedup_def, 4),
            "base_text_bytes": text_size_bytes(base_bin),
            "def_text_bytes": text_size_bytes(bolt_def_bin),
            "checksum": base_res["output"],
        }

        if args.mode == "compare":
            td_flags = ["--threaded-dispatch"] + args.extra_td_flags
            td_log = run_cmd(
                [args.bolt, str(base_bin), f"-data={fdata_file}"]
                + bolt_default_flags
                + td_flags
                + ["-o", str(bolt_td_bin)]
            ).stdout
            (opt_dir / f"{name}.bolt_td.log").write_text(td_log)
            td_res = measure_binary(
                bolt_td_bin,
                b["test_args"],
                warmup=args.warmup,
                runs=args.runs,
                core=args.core,
            )
            if td_res["output"] != base_res["output"]:
                raise AssertionError(
                    f"[{name}] BOLT-TD output mismatch: {td_res['output']} vs {base_res['output']}"
                )
            if b["cold_args"]:
                cold_base = run_cmd(
                    ["taskset", "-c", str(args.core), str(base_bin)] + b["cold_args"]
                ).stdout.strip()
                cold_td = run_cmd(
                    ["taskset", "-c", str(args.core), str(bolt_td_bin)] + b["cold_args"]
                ).stdout.strip()
                if cold_base != cold_td:
                    raise AssertionError(
                        f"[{name}] Cold-path output mismatch: {cold_td} vs {cold_base}"
                    )
            td_vs_base = base_res["median_ms"] / td_res["median_ms"]
            td_vs_def = def_res["median_ms"] / td_res["median_ms"]
            print(
                f"  BOLT-TD     : {td_res['median_ms']:8.2f} ms "
                f"({td_vs_base:.3f}x vs Base, {td_vs_def:.3f}x vs Default, stdev={td_res['stdev_ms']:.2f}) | OK"
            )
            row.update(
                {
                    "bolt_td_median_ms": round(td_res["median_ms"], 3),
                    "bolt_td_mean_ms": round(td_res["mean_ms"], 3),
                    "bolt_td_stdev_ms": round(td_res["stdev_ms"], 3),
                    "td_vs_base_speedup": round(td_vs_base, 4),
                    "td_vs_def_speedup": round(td_vs_def, 4),
                    "td_text_bytes": text_size_bytes(bolt_td_bin),
                }
            )
        rows.append(row)

    csv_path = Path(f"{out_prefix}.csv")
    json_path = Path(f"{out_prefix}.json")
    with open(csv_path, "w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
        writer.writeheader()
        writer.writerows(rows)
    json_path.write_text(json.dumps(rows, indent=2))
    print(f"\nSaved results to {csv_path} and {json_path}")


if __name__ == "__main__":
    main()
