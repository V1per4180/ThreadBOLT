#!/usr/bin/env python3
"""
Self-contained container reproduction script for /workspace/scripts/run_all.sh.
1. Instruments & collects .fdata on training inputs for all 6 benchmarks.
2. Generates BOLT-Default and BOLT-TD binaries upfront.
3. Measures Base, BOLT-Default, and BOLT-TD in interleaved rounds (prevents
   thermal/battery/P-E-core drift across phases) + verifies cold-path outputs.
"""

import os
import re
import statistics
import subprocess
import time
from pathlib import Path

WS = Path("/workspace")
BOLT = WS / "bin" / "llvm-bolt"
TMP = Path("/tmp/bolt_eval")
TMP.mkdir(parents=True, exist_ok=True)

BOLT_FLAGS = [
    "-reorder-blocks=ext-tsp",
    "-reorder-functions=cdsort",
    "-split-functions",
    "-icp=all",
    "-dyno-stats",
]


def run_cmd(cmd):
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(map(str, cmd))}\n{res.stdout}")
    return res.stdout


def get_pin_prefix():
    core = os.environ.get("BOLT_PIN_CORE", "").strip()
    if not core:
        return []
    res = subprocess.run(["taskset", "-c", core, "true"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return ["taskset", "-c", core] if res.returncode == 0 else []


PIN_PREFIX = get_pin_prefix()


def measure_interleaved(bins_map, args, warmup=1, runs=5):
    """Run Base, BOLT-Default, BOLT-TD interleaved per round so they share the same CPU/thermal window."""
    expected = None
    times = {k: [] for k in bins_map}

    for _ in range(warmup):
        for k, b in bins_map.items():
            out = run_cmd(PIN_PREFIX + [str(b)] + args).strip()
            if expected is None:
                expected = out
            elif out != expected:
                raise AssertionError(f"Output mismatch in warmup ({k}): {out!r} vs {expected!r}")

    order = list(bins_map.keys())
    for _ in range(runs):
        for k in order:
            cmd = PIN_PREFIX + [str(bins_map[k])] + args
            t0 = time.perf_counter()
            out = run_cmd(cmd).strip()
            t1 = time.perf_counter()
            if out != expected:
                raise AssertionError(f"Output mismatch in run ({k}): {out!r} vs {expected!r}")
            times[k].append((t1 - t0) * 1000.0)

    return expected, {k: statistics.median(v) for k, v in times.items()}


def hot_text_bytes(bin_path):
    out = run_cmd(["readelf", "-S", "-W", str(bin_path)])
    for line in out.splitlines():
        m = re.search(r"\[\s*\d+\]\s+\.text\s+\S+\s+[0-9a-f]+\s+[0-9a-f]+\s+([0-9a-f]+)", line)
        if m:
            return int(m.group(1), 16)
    return 0


def parse_td(log):
    m = re.search(
        r"ThreadedDispatch: modified (\d+) functions, hubs\(P1=(\d+), P2=(\d+), P2Latched=(\d+)\), "
        r"duplicatedPreds=(\d+), eliminatedDynamicUncondJumps=(\d+), addedStaticInsts=(\d+)",
        log,
    )
    if not m:
        return 0, 0
    return int(m.group(5)), int(m.group(6))


def parse_uncond_after(log):
    idx = log.find("after all optimizations before SCTC and FOP:")
    if idx == -1:
        return 0
    vals = re.findall(r"(\d+)\s+:\s+executed unconditional branches", log[idx:])
    return int(vals[-1]) if vals else 0


def main():
    lua_dir = WS / "benchmarks" / "lua"
    benches = [
        ("lua", WS / "benchmarks/lua/lua", [str(lua_dir / "train.lua")], [str(lua_dir / "test.lua")], [str(lua_dir / "cold_check.lua")]),
        ("vm_bench", WS / "benchmarks/vm_bench/vm_bench", ["train"], ["test"], ["cold"]),
        ("fsm_bench", WS / "benchmarks/fsm_bench/fsm_bench", ["train"], ["test"], ["cold"]),
        ("neg_matmul", WS / "benchmarks/negative/neg_matmul", ["train"], ["test"], None),
        ("neg_gather", WS / "benchmarks/negative/neg_gather", ["train"], ["test"], None),
        ("neg_skewed_switch", WS / "benchmarks/negative/neg_skewed_switch", ["train"], ["test"], None),
    ]

    print(run_cmd([str(BOLT), "--version"]).strip())
    pin_desc = f"pinned ({' '.join(PIN_PREFIX)})" if PIN_PREFIX else "unpinned + interleaved A/B/C rounds"
    print(f"Scheduling mode: {pin_desc}\n")

    results = []
    for name, bin_path, train_args, test_args, cold_args in benches:
        print(f">>> Processing {name} ...")
        inst_bin = TMP / f"{name}.inst"
        fdata = TMP / f"{name}.fdata"
        def_bin = TMP / f"{name}.bolt_default"
        td_bin = TMP / f"{name}.bolt_td"
        if fdata.exists():
            fdata.unlink()

        run_cmd([str(BOLT), str(bin_path), "-instrument", f"--instrumentation-file={fdata}", "-o", str(inst_bin)])
        run_cmd(PIN_PREFIX + [str(inst_bin)] + train_args)

        def_log = run_cmd([str(BOLT), str(bin_path), f"-data={fdata}"] + BOLT_FLAGS + ["-o", str(def_bin)])
        td_log = run_cmd([str(BOLT), str(bin_path), f"-data={fdata}"] + BOLT_FLAGS + ["--threaded-dispatch", "-o", str(td_bin)])

        if cold_args:
            c_base = run_cmd([str(bin_path)] + cold_args)
            c_td = run_cmd([str(td_bin)] + cold_args)
            assert c_base == c_td, f"{name} cold-path mismatch"

        _, meds = measure_interleaved(
            {"Base": bin_path, "Default": def_bin, "TD": td_bin},
            test_args,
            warmup=1,
            runs=5,
        )

        dup_preds, _ = parse_td(td_log)
        uncond_def = parse_uncond_after(def_log)
        uncond_td = parse_uncond_after(td_log)
        uncond_pct = ((uncond_td - uncond_def) / uncond_def * 100.0) if uncond_def > 0 else 0.0

        text_def = hot_text_bytes(def_bin)
        text_td = hot_text_bytes(td_bin)
        results.append(
            {
                "name": name,
                "base_ms": meds["Base"],
                "def_ms": meds["Default"],
                "td_ms": meds["TD"],
                "speedup": meds["Default"] / meds["TD"],
                "gain_pct": (meds["Default"] - meds["TD"]) / meds["Default"] * 100.0,
                "dup_preds": dup_preds,
                "uncond_pct": uncond_pct,
                "text_delta": text_td - text_def,
            }
        )

    print("\n==================== BOLT --threaded-dispatch Reproduction Summary ====================")
    print(
        f"{'Benchmark':<19} {'Base(ms)':>9} {'Default(ms)':>11} {'TD(ms)':>9} "
        f"{'TD/Def':>8} {'Gain':>8} {'DupPreds':>9} {'UncondJmp':>10} {'HotText':>9} {'Check':>6}"
    )
    print("-" * 107)
    for r in results:
        print(
            f"{r['name']:<19} {r['base_ms']:9.2f} {r['def_ms']:11.2f} {r['td_ms']:9.2f} "
            f"{r['speedup']:7.3f}x {r['gain_pct']:+7.2f}% {r['dup_preds']:9d} {r['uncond_pct']:+9.2f}% "
            f"{r['text_delta']:+8d}B {'PASS':>6}"
        )


if __name__ == "__main__":
    main()
