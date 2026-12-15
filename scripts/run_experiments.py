#!/usr/bin/env python3
"""
M5 Complete Experimental Suite:
  1. Main comparison: 6 benchmarks x {Base, BOLT-Default, BOLT-TD} (1 warmup + 7 runs, taskset -c 0)
  2. Ablation study: max-dup-preds in {0, 4, 8, 16, 32, 64} on lua, vm_bench, fsm_bench
  3. Dyno-stats extraction (BOLT-Default vs BOLT-TD)
  4. Valgrind Cachegrind (--branch-sim=yes) indirect branch misprediction analysis
Outputs CSV, JSON, and Markdown tables into results/.
"""

import csv
import json
import os
import re
import statistics
import subprocess
import time
from pathlib import Path

BOLT = os.path.expanduser("~/llvm-bolt-proj/build/bin/llvm-bolt")
WORK = Path(os.path.expanduser("~/llvm-bolt-proj/work"))
PROJ = Path(__file__).resolve().parent.parent
RESULTS = PROJ / "results"
RESULTS.mkdir(parents=True, exist_ok=True)

BOLT_DEFAULT_FLAGS = [
    "-reorder-blocks=ext-tsp",
    "-reorder-functions=cdsort",
    "-split-functions",
    "-icp=all",
    "-dyno-stats",
]


def run_cmd(cmd):
    res = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if res.returncode != 0:
        raise RuntimeError(f"Command failed ({res.returncode}): {' '.join(cmd)}\n{res.stdout}")
    return res.stdout


def measure(bin_path, args, warmup=1, runs=7, core=0):
    cmd = ["taskset", "-c", str(core), str(bin_path)] + args
    expected = None
    for _ in range(warmup):
        out = run_cmd(cmd).strip()
        if expected is None:
            expected = out
        elif out != expected:
            raise AssertionError(f"Output mismatch in warmup for {cmd}")

    times = []
    for _ in range(runs):
        t0 = time.perf_counter()
        out = run_cmd(cmd).strip()
        t1 = time.perf_counter()
        if out != expected:
            raise AssertionError(f"Output mismatch in run for {cmd}")
        times.append((t1 - t0) * 1000.0)

    return {
        "output": expected,
        "median_ms": statistics.median(times),
        "mean_ms": statistics.mean(times),
        "stdev_ms": statistics.stdev(times) if len(times) > 1 else 0.0,
        "times_ms": [round(t, 3) for t in times],
    }


def elf_section_sizes(bin_path):
    out = run_cmd(["readelf", "-S", "-W", str(bin_path)])
    sizes = {"text": 0, "text_cold": 0, "rodata": 0}
    for line in out.splitlines():
        m = re.search(r"\[\s*\d+\]\s+(\.\S+)\s+\S+\s+[0-9a-f]+\s+[0-9a-f]+\s+([0-9a-f]+)", line)
        if not m:
            continue
        sec, hex_sz = m.group(1), int(m.group(2), 16)
        if sec == ".text":
            sizes["text"] = hex_sz
        elif sec == ".text.cold":
            sizes["text_cold"] = hex_sz
        elif sec == ".rodata":
            sizes["rodata"] = hex_sz
    return sizes


def parse_td_stats(log_text):
    m = re.search(
        r"ThreadedDispatch: modified (\d+) functions, hubs\(P1=(\d+), P2=(\d+), P2Latched=(\d+)\), "
        r"duplicatedPreds=(\d+), eliminatedDynamicUncondJumps=(\d+), addedStaticInsts=(\d+)",
        log_text,
    )
    if not m:
        return {}
    return {
        "modified_funcs": int(m.group(1)),
        "hubs_p1": int(m.group(2)),
        "hubs_p2": int(m.group(3)),
        "hubs_p2_latched": int(m.group(4)),
        "duplicated_preds": int(m.group(5)),
        "elim_uncond_jmps": int(m.group(6)),
        "added_static_insts": int(m.group(7)),
    }


def parse_dynostats_after(log_text):
    # BOLT prints two blocks of dyno-stats when -dyno-stats is passed:
    # 1) before optimizations, 2) after all optimizations before SCTC and FOP (absolute + delta %)
    idx = log_text.find("after all optimizations before SCTC and FOP:")
    if idx == -1:
        return {}
    sub = log_text[idx:]
    # Second table inside that section has the "(...%)" deltas; or first table is before SCTC.
    # Actually BOLT prints two tables inside DynoStatsPrintPass? Look at earlier smoke test:
    # First table = before optimizations (no % in parens), Second table = after pass (with % or (=)).
    tables = re.findall(r"(\d+)\s+:\s+executed unconditional branches", sub)
    insts = re.findall(r"(\d+)\s+:\s+executed instructions", sub)
    jt_br = re.findall(r"(\d+)\s+:\s+taken jump table branches", sub)
    tot_br = re.findall(r"(\d+)\s+:\s+total branches", sub)
    taken_br = re.findall(r"(\d+)\s+:\s+taken branches", sub)
    if not insts:
        return {}
    return {
        "exec_insts": int(insts[-1]),
        "exec_uncond_branches": int(tables[-1]) if tables else 0,
        "taken_jt_branches": int(jt_br[-1]) if jt_br else 0,
        "total_branches": int(tot_br[-1]) if tot_br else 0,
        "taken_branches": int(taken_br[-1]) if taken_br else 0,
    }


def parse_valgrind(bin_path, args):
    out = run_cmd(
        [
            "valgrind",
            "--tool=cachegrind",
            "--branch-sim=yes",
            "--cachegrind-out-file=/dev/null",
            str(bin_path),
        ]
        + args
    )
    irefs = re.search(r"I refs:\s+([\d,]+)", out)
    br = re.search(r"Branches:\s+([\d,]+)\s+\(\s*([\d,]+)\s+cond\s+\+\s*([\d,]+)\s+ind\)", out)
    mis = re.search(r"Mispredicts:\s+([\d,]+)\s+\(\s*([\d,]+)\s+cond\s+\+\s*([\d,]+)\s+ind\)", out)
    def num(s):
        return int(s.replace(",", ""))
    bi = num(br.group(3))
    bim = num(mis.group(3))
    bc = num(br.group(2))
    bcm = num(mis.group(2))
    return {
        "i_refs": num(irefs.group(1)),
        "cond_branches": bc,
        "cond_mispreds": bcm,
        "ind_branches": bi,
        "ind_mispreds": bim,
        "ind_mispred_pct": round(100.0 * bim / bi, 2) if bi > 0 else 0.0,
        "total_mispreds": num(mis.group(1)),
    }


def main():
    lua_dir = PROJ / "benchmarks" / "lua"
    benchmarks = [
        ("lua", "Positive (Interpreter)", [str(lua_dir / "test.lua")], [str(lua_dir / "cold_check.lua")]),
        ("vm_bench", "Positive (Bytecode VM)", ["test"], ["cold"]),
        ("fsm_bench", "Positive (32-state FSM)", ["test"], ["cold"]),
        ("neg_matmul", "Negative (Compute-bound)", ["test"], None),
        ("neg_gather", "Negative (Memory-bound)", ["test"], None),
        ("neg_skewed_switch", "Negative (95%-skewed switch)", ["test"], None),
    ]

    bin_dir = WORK / "bin"
    fdata_dir = WORK / "fdata"
    opt_dir = WORK / "opt"

    # 1. Main Comparison (7 runs)
    print("=== [Exp 1] Main Comparison (1 warmup + 7 runs, taskset -c 0) ===")
    main_rows = []
    dyno_rows = []
    for name, cat, test_args, cold_args in benchmarks:
        base_bin = bin_dir / name
        fdata = fdata_dir / f"{name}.fdata"
        def_bin = opt_dir / f"{name}.bolt_default"
        td_bin = opt_dir / f"{name}.bolt_td"

        def_log = run_cmd([BOLT, str(base_bin), f"-data={fdata}"] + BOLT_DEFAULT_FLAGS + ["-o", str(def_bin)])
        td_log = run_cmd([BOLT, str(base_bin), f"-data={fdata}"] + BOLT_DEFAULT_FLAGS + ["--threaded-dispatch", "-o", str(td_bin)])

        r_base = measure(base_bin, test_args, warmup=1, runs=7)
        r_def = measure(def_bin, test_args, warmup=1, runs=7)
        r_td = measure(td_bin, test_args, warmup=1, runs=7)
        assert r_base["output"] == r_def["output"] == r_td["output"], f"Checksum mismatch on {name}"

        if cold_args:
            assert run_cmd([str(base_bin)] + cold_args) == run_cmd([str(td_bin)] + cold_args)

        sz_base = elf_section_sizes(base_bin)
        sz_def = elf_section_sizes(def_bin)
        sz_td = elf_section_sizes(td_bin)
        td_stats = parse_td_stats(td_log)

        row = {
            "name": name,
            "category": cat,
            "base_med_ms": round(r_base["median_ms"], 2),
            "base_stdev_ms": round(r_base["stdev_ms"], 2),
            "def_med_ms": round(r_def["median_ms"], 2),
            "def_stdev_ms": round(r_def["stdev_ms"], 2),
            "td_med_ms": round(r_td["median_ms"], 2),
            "td_stdev_ms": round(r_td["stdev_ms"], 2),
            "def_vs_base": round(r_base["median_ms"] / r_def["median_ms"], 3),
            "td_vs_base": round(r_base["median_ms"] / r_td["median_ms"], 3),
            "td_vs_def": round(r_def["median_ms"] / r_td["median_ms"], 3),
            "td_gain_over_def_pct": round((r_def["median_ms"] - r_td["median_ms"]) / r_def["median_ms"] * 100.0, 2),
            "def_hot_text_B": sz_def["text"],
            "td_hot_text_B": sz_td["text"],
            "hot_text_delta_B": sz_td["text"] - sz_def["text"],
            "hot_text_delta_pct": round((sz_td["text"] - sz_def["text"]) / max(1, sz_def["text"]) * 100.0, 2),
            "rodata_delta_B": sz_td["rodata"] - sz_def["rodata"],
            "dup_preds": td_stats.get("duplicated_preds", 0),
            "added_insts": td_stats.get("added_static_insts", 0),
            "elim_uncond_jmps": td_stats.get("elim_uncond_jmps", 0),
        }
        main_rows.append(row)
        print(
            f"  {name:18s}: Base={row['base_med_ms']:7.2f} | Default={row['def_med_ms']:7.2f} ({row['def_vs_base']:.3f}x) "
            f"| TD={row['td_med_ms']:7.2f} ({row['td_vs_base']:.3f}x vs Base, {row['td_vs_def']:.3f}x vs Def, {row['td_gain_over_def_pct']:+.2f}%) "
            f"| HotText {row['hot_text_delta_B']:+d}B ({row['hot_text_delta_pct']:+.2f}%)"
        )

        ds_def = parse_dynostats_after(def_log)
        ds_td = parse_dynostats_after(td_log)
        if ds_def and ds_td:
            dyno_rows.append({
                "name": name,
                "def_insts": ds_def["exec_insts"],
                "td_insts": ds_td["exec_insts"],
                "insts_delta_pct": round((ds_td["exec_insts"] - ds_def["exec_insts"]) / max(1, ds_def["exec_insts"]) * 100.0, 2),
                "def_uncond_jmps": ds_def["exec_uncond_branches"],
                "td_uncond_jmps": ds_td["exec_uncond_branches"],
                "uncond_delta_pct": round((ds_td["exec_uncond_branches"] - ds_def["exec_uncond_branches"]) / max(1, ds_def["exec_uncond_branches"]) * 100.0, 2),
                "def_total_br": ds_def["total_branches"],
                "td_total_br": ds_td["total_branches"],
                "def_taken_br": ds_def["taken_branches"],
                "td_taken_br": ds_td["taken_branches"],
            })

    # 2. Ablation Study: max-dup-preds in {0, 4, 8, 16, 32, 64}
    print("\n=== [Exp 2] Ablation Study: --threaded-dispatch-max-dup-preds ===")
    ablation_rows = []
    for name, _, test_args, _ in benchmarks[:3]:
        base_bin = bin_dir / name
        fdata = fdata_dir / f"{name}.fdata"
        def_med = next(r["def_med_ms"] for r in main_rows if r["name"] == name)
        def_hot_text = next(r["def_hot_text_B"] for r in main_rows if r["name"] == name)

        for k in [0, 4, 8, 16, 32, 64]:
            out_bin = opt_dir / f"{name}.ablation_k{k}"
            flags = [BOLT, str(base_bin), f"-data={fdata}"] + BOLT_DEFAULT_FLAGS
            if k > 0:
                flags += ["--threaded-dispatch", f"--threaded-dispatch-max-dup-preds={k}"]
            log = run_cmd(flags + ["-o", str(out_bin)])
            res = measure(out_bin, test_args, warmup=1, runs=5)
            sz = elf_section_sizes(out_bin)
            st = parse_td_stats(log) if k > 0 else {}
            speedup = def_med / res["median_ms"]
            text_delta = sz["text"] - def_hot_text
            text_delta_pct = text_delta / max(1, def_hot_text) * 100.0
            arow = {
                "name": name,
                "max_dup_preds": k,
                "actual_dup_preds": st.get("duplicated_preds", 0),
                "added_insts": st.get("added_static_insts", 0),
                "med_ms": round(res["median_ms"], 2),
                "stdev_ms": round(res["stdev_ms"], 2),
                "speedup_vs_def": round(speedup, 3),
                "hot_text_B": sz["text"],
                "hot_text_delta_B": text_delta,
                "hot_text_delta_pct": round(text_delta_pct, 2),
            }
            ablation_rows.append(arow)
            print(
                f"  {name:10s} k={k:2d} (actual={arow['actual_dup_preds']:2d}): "
                f"{arow['med_ms']:7.2f} ms ({arow['speedup_vs_def']:.3f}x vs Def) | "
                f"HotText {arow['hot_text_delta_B']:+5d}B ({arow['hot_text_delta_pct']:+.2f}%)"
            )

    # 3. Valgrind Cachegrind Branch Simulation
    print("\n=== [Exp 3] Valgrind Cachegrind (--branch-sim=yes) ===")
    vg_targets = [
        ("lua", [str(lua_dir / "test.lua")]),
        ("vm_bench", ["train"]),  # 1M iters (~20M bytecodes) for fast simulation
        ("fsm_bench", ["test"]),
    ]
    vg_rows = []
    for name, vg_args in vg_targets:
        for cfg_name, bin_path in [
            ("Base", bin_dir / name),
            ("BOLT-Default", opt_dir / f"{name}.bolt_default"),
            ("BOLT-TD", opt_dir / f"{name}.bolt_td"),
        ]:
            v = parse_valgrind(bin_path, vg_args)
            v["name"] = name
            v["config"] = cfg_name
            vg_rows.append(v)
            print(
                f"  {name:10s} [{cfg_name:12s}]: I_refs={v['i_refs']:,} | "
                f"Ind={v['ind_branches']:,}, IndMispred={v['ind_mispreds']:,} ({v['ind_mispred_pct']:.2f}%) | "
                f"CondMispred={v['cond_mispreds']:,}"
            )

    # Save CSVs & JSON
    def write_csv(path, rows):
        if not rows:
            return
        with open(path, "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0].keys()))
            w.writeheader()
            w.writerows(rows)

    write_csv(RESULTS / "exp1_main.csv", main_rows)
    write_csv(RESULTS / "exp2_ablation.csv", ablation_rows)
    write_csv(RESULTS / "exp3_dynostats.csv", dyno_rows)
    write_csv(RESULTS / "exp4_valgrind_branch.csv", vg_rows)
    (RESULTS / "m5_all_results.json").write_text(
        json.dumps(
            {
                "main": main_rows,
                "ablation": ablation_rows,
                "dynostats": dyno_rows,
                "valgrind": vg_rows,
            },
            indent=2,
        )
    )
    print(f"\nAll M5 experiment results archived in {RESULTS}")


if __name__ == "__main__":
    main()
