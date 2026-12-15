#!/usr/bin/env python3
"""
Self-contained container reproduction script for /workspace/scripts/run_all.sh.
1. Instruments & collects .fdata on training inputs for all 6 benchmarks.
2. Generates BOLT-Default and BOLT-TD binaries upfront.
3. Measures Base, BOLT-Default, and BOLT-TD in interleaved rounds (prevents
   thermal/battery/P-E-core drift across phases), verifies cold-path outputs,
   checks ELF .text/.rodata deltas, dyno-stats, and objdump zero-diff on negatives.
4. Optional --ablation sweeps --threaded-dispatch-max-dup-preds in {0,4,8,16,32,64}.
"""

import argparse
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

    meds = {k: statistics.median(v) for k, v in times.items()}
    stdevs = {k: (statistics.stdev(v) if len(v) > 1 else 0.0) for k, v in times.items()}
    return expected, meds, stdevs


def elf_section_sizes(bin_path):
    out = run_cmd(["readelf", "-S", "-W", str(bin_path)])
    sizes = {"text": 0, "rodata": 0}
    for line in out.splitlines():
        m = re.search(r"\[\s*\d+\]\s+(\.\S+)\s+\S+\s+[0-9a-f]+\s+[0-9a-f]+\s+([0-9a-f]+)", line)
        if not m:
            continue
        sec, hex_sz = m.group(1), int(m.group(2), 16)
        if sec == ".text":
            sizes["text"] = hex_sz
        elif sec == ".rodata":
            sizes["rodata"] = hex_sz
    return sizes


def parse_td(log):
    m = re.search(
        r"ThreadedDispatch: modified (\d+) functions, hubs\(P1=(\d+), P2=(\d+), P2Latched=(\d+)\), "
        r"duplicatedPreds=(\d+), eliminatedDynamicUncondJumps=(\d+), addedStaticInsts=(\d+)",
        log,
    )
    if not m:
        return {"p1": 0, "p2": 0, "p2l": 0, "dup_preds": 0, "elim_jmps": 0, "added_insts": 0}
    return {
        "p1": int(m.group(2)),
        "p2": int(m.group(3)),
        "p2l": int(m.group(4)),
        "dup_preds": int(m.group(5)),
        "elim_jmps": int(m.group(6)),
        "added_insts": int(m.group(7)),
    }


def parse_dynostats_after(log):
    idx = log.find("after all optimizations before SCTC and FOP:")
    if idx == -1:
        return {"insts": 0, "uncond": 0}
    sub = log[idx:]
    insts = re.findall(r"(\d+)\s+:\s+executed instructions", sub)
    uncond = re.findall(r"(\d+)\s+:\s+executed unconditional branches", sub)
    return {
        "insts": int(insts[-1]) if insts else 0,
        "uncond": int(uncond[-1]) if uncond else 0,
    }


def disasm_diff_count(bin_a, bin_b):
    """Compare objdump -d disassembly lines (skipping the file-format header line)."""
    da = run_cmd(["objdump", "-d", str(bin_a)]).splitlines()[2:]
    db = run_cmd(["objdump", "-d", str(bin_b)]).splitlines()[2:]
    if len(da) != len(db):
        return abs(len(da) - len(db)) + sum(1 for a, b in zip(da, db) if a != b)
    return sum(1 for a, b in zip(da, db) if a != b)


def fmt_count(n):
    if n >= 1_000_000:
        return f"{n / 1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n / 1_000:.1f}K"
    return str(n)


def main():
    parser = argparse.ArgumentParser(description="ThreadBOLT container evaluation suite")
    parser.add_argument("--runs", type=int, default=5, help="Measured interleaved rounds (default: 5)")
    parser.add_argument("--ablation", action="store_true", help="Also run max-dup-preds ablation sweep (0..64)")
    args = parser.parse_args()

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
    print(f"Scheduling mode: {pin_desc} | runs={args.runs}\n")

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

        cold_status = "N/A"
        if cold_args:
            c_base = run_cmd([str(bin_path)] + cold_args)
            c_td = run_cmd([str(td_bin)] + cold_args)
            assert c_base == c_td, f"{name} cold-path mismatch"
            cold_status = "PASS"

        _, meds, stdevs = measure_interleaved(
            {"Base": bin_path, "Default": def_bin, "TD": td_bin},
            test_args,
            warmup=1,
            runs=args.runs,
        )

        td_stats = parse_td(td_log)
        ds_def = parse_dynostats_after(def_log)
        ds_td = parse_dynostats_after(td_log)
        inst_pct = ((ds_td["insts"] - ds_def["insts"]) / ds_def["insts"] * 100.0) if ds_def["insts"] > 0 else 0.0
        uncond_pct = ((ds_td["uncond"] - ds_def["uncond"]) / ds_def["uncond"] * 100.0) if ds_def["uncond"] > 0 else 0.0

        sz_def = elf_section_sizes(def_bin)
        sz_td = elf_section_sizes(td_bin)

        if name.startswith("neg_"):
            diffs = disasm_diff_count(def_bin, td_bin)
            assert diffs == 0, f"Unexpected binary diff on negative benchmark {name}: {diffs} lines"
            disasm_status = "0 diff"
        else:
            disasm_status = "mutated"

        results.append(
            {
                "name": name,
                "base_ms": meds["Base"],
                "def_ms": meds["Default"],
                "td_ms": meds["TD"],
                "td_sd": stdevs["TD"],
                "td_vs_base": meds["Base"] / meds["TD"],
                "td_vs_def": meds["Default"] / meds["TD"],
                "gain_pct": (meds["Default"] - meds["TD"]) / meds["Default"] * 100.0,
                "cold": cold_status,
                "hubs": f"{td_stats['p1']}/{td_stats['p2']}/{td_stats['p2l']}",
                "dup_preds": td_stats["dup_preds"],
                "add_insts": td_stats["added_insts"],
                "text_delta": sz_td["text"] - sz_def["text"],
                "rodata_delta": sz_td["rodata"] - sz_def["rodata"],
                "inst_pct": inst_pct,
                "uncond_def": ds_def["uncond"],
                "uncond_td": ds_td["uncond"],
                "uncond_pct": uncond_pct,
                "disasm": disasm_status,
            }
        )

    print("\n==================== [1/2] Performance & Correctness Summary ====================")
    print(
        f"{'Benchmark':<18} {'Base(ms)':>9} {'Def(ms)':>9} {'TD(ms±sd)':>15} "
        f"{'TD/Base':>8} {'TD/Def':>8} {'Gain':>8} {'Cold':>6} {'Out':>5}"
    )
    print("-" * 94)
    for r in results:
        td_str = f"{r['td_ms']:.2f}±{r['td_sd']:.2f}"
        print(
            f"{r['name']:<18} {r['base_ms']:9.2f} {r['def_ms']:9.2f} {td_str:>15} "
            f"{r['td_vs_base']:7.3f}x {r['td_vs_def']:7.3f}x {r['gain_pct']:+7.2f}% "
            f"{r['cold']:>6} {'PASS':>5}"
        )

    print("\n================= [2/2] Mechanism, Size & Zero-Mutation Summary =================")
    print(
        f"{'Benchmark':<18} {'P1/P2/P2L':>10} {'Dup':>4} {'+Inst':>6} {'HotText':>8} {'Rodata':>7} "
        f"{'DynInst':>8} {'UncondJmp (Def->TD)':>25} {'Disasm':>8}"
    )
    print("-" * 102)
    for r in results:
        uncond_str = f"{fmt_count(r['uncond_def'])}->{fmt_count(r['uncond_td'])} ({r['uncond_pct']:+.1f}%)"
        print(
            f"{r['name']:<18} {r['hubs']:>10} {r['dup_preds']:4d} {r['add_insts']:6d} "
            f"{r['text_delta']:+7d}B {r['rodata_delta']:+6d}B {r['inst_pct']:+7.2f}% "
            f"{uncond_str:>25} {r['disasm']:>8}"
        )

    if args.ablation:
        print("\n=========== [3/3] Ablation Study (--threaded-dispatch-max-dup-preds) ===========")
        print(f"{'Benchmark':<12} {'k':>4} {'DupPreds':>9} {'HotText':>9} {'Time(ms)':>10} {'vs Def':>8}")
        print("-" * 58)
        for name, bin_path, _, test_args, _ in benches[:3]:
            fdata = TMP / f"{name}.fdata"
            def_ms = next(r["def_ms"] for r in results if r["name"] == name)
            def_text = elf_section_sizes(TMP / f"{name}.bolt_default")["text"]
            for k in [0, 4, 8, 16, 32, 64]:
                out_bin = TMP / f"{name}.ab_k{k}"
                flags = [str(BOLT), str(bin_path), f"-data={fdata}"] + BOLT_FLAGS
                if k > 0:
                    flags += ["--threaded-dispatch", f"--threaded-dispatch-max-dup-preds={k}"]
                log = run_cmd(flags + ["-o", str(out_bin)])
                _, meds, _ = measure_interleaved({"k": out_bin}, test_args, warmup=1, runs=3)
                td_st = parse_td(log) if k > 0 else {"dup_preds": 0}
                t_delta = elf_section_sizes(out_bin)["text"] - def_text
                print(
                    f"{name:<12} {k:4d} {td_st['dup_preds']:9d} {t_delta:+8d}B "
                    f"{meds['k']:10.2f} {def_ms / meds['k']:7.3f}x"
                )


if __name__ == "__main__":
    main()
