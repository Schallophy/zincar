"""estimate.py — run the two allocations on the real bench IR, count intervals/spills, estimate cost.

Usage:

    python3.12 experiments/regalloc_proto/estimate.py \
        --ir /tmp/regalloc-ir --asm /tmp/regalloc-asm --regs 10

The cost model is an **estimate with a stated measure**, not a measurement:

  * baseline = the current backend's slot model (one load per operand, one store per result),
    but **without** the two local optimizations x0 cache and "single use stays off the stack".
    So the baseline stack count here is **higher** than the real .s; the real .s count is read
    separately from --asm and shown alongside, so the estimate is not mistaken for a measurement.
  * after allocation: operands/results with a register home no longer touch the stack; spilled ones
    still cost one load/store; an immediate costs one mov; compare/modulo/divide count 1-2 ALU ops;
    call arguments count as one move.
  * callee-saved save/restore is charged separately at 2*ceil(registers used/2) per function, not spread into the hot loop.
"""

from __future__ import annotations

import argparse
import math
import re
from pathlib import Path

from irparse import I, T, Module, parse_file, uses_of
from regalloc import (
    Analyzed, analyze, build_cfg, loop_blocks, tnames, uses,
)

CMP_OPS = {"<", "<=", ">", ">=", "==", "!="}


# ---------------------------------------------------------------------------
# cost

def val_cost(key, home) -> tuple[int, int, int]:
    """Read operands into values usable by the ALU/memory access: (instruction, stack reads, stack writes)."""
    if key is None:                     # immediate
        return (1, 0, 0)
    if home is None:                    # stack slot
        return (1, 1, 0)
    return (0, 0, 0)


def dst_cost(home) -> tuple[int, int, int]:
    if home is None:
        return (1, 0, 1)
    return (0, 0, 0)


def add(*parts):
    return tuple(sum(p[i] for p in parts) for i in range(3))


def ins_cost(az: Analyzed, i: int, ins, homes: bool) -> tuple[int, int, int]:
    """Emission cost of an IR instruction before/after allocation. homes=False means everything is spilled to the stack."""
    if not homes:
        hu = lambda k: None          # noqa: E731
        hd = lambda k: None          # noqa: E731
    else:
        hu = lambda k: az.home_use(i, k) if k is not None else 0
        hd = lambda k: az.home_def(i, k)

    op = ins.op
    if op == "Label":
        return (0, 0, 0)
    if op == "Jump":
        return (1, 0, 0)

    if op == "Const":
        return add((1, 0, 0), dst_cost(hd(("t", ins.dst))))

    if op == "Copy":
        src = ins.a
        k = (src.kind, src.num) if src.kind in (T, "p") else None
        c = val_cost(k, hu(k))
        home_s = hu(k)
        home_d = hd(("t", ins.dst))
        if k is not None and home_s == home_d and home_s is not None:
            return (0, 0, 0)
        return add(c, dst_cost(home_d))

    if op == "Binop":
        alu = 2 if (ins.name in CMP_OPS or ins.name == "%") else 1
        a = (ins.a.kind, ins.a.num) if ins.a.kind in (T, "p") else None
        b = (ins.b.kind, ins.b.num) if ins.b.kind in (T, "p") else None
        return add((alu, 0, 0), val_cost(a, hu(a)), val_cost(b, hu(b)),
                   dst_cost(hd(("t", ins.dst))))

    if op == "Load":
        a = (ins.a.kind, ins.a.num) if ins.a.kind in (T, "p") else None
        extra = 0 if (ins.imm >= 0 and ins.imm % ins.width == 0 and ins.imm <= 32760) else 1
        return add(val_cost(a, hu(a)), (1 + extra, 0, 0),
                   dst_cost(hd(("t", ins.dst))))

    if op == "Store":
        a = (ins.a.kind, ins.a.num) if ins.a.kind in (T, "p") else None
        b = (ins.b.kind, ins.b.num) if ins.b.kind in (T, "p") else None
        extra = 0 if (ins.imm >= 0 and ins.imm % ins.width == 0 and ins.imm <= 32760) else 1
        return add(val_cost(a, hu(a)), val_cost(b, hu(b)), (1 + extra, 0, 0))

    if op == "Branch":
        a = (ins.a.kind, ins.a.num) if ins.a.kind in (T, "p") else None
        return add(val_cost(a, hu(a)), (2, 0, 0))       # cbnz + b

    if op in ("Call", "Syscall"):
        args = sum(1 for v in ins.args if v.kind != I) + sum(1 for v in ins.args if v.kind == I)
        head = 1 if op == "Call" else 3                 # bl / (mov x16, svc, cneg)
        dst = dst_cost(hd(("t", ins.dst))) if ins.dst is not None else (0, 0, 0)
        if ins.dst is not None and dst == (0, 0, 0):
            dst = (1, 0, 0)                             # mov xhome, x0
        return add((args + head, 0, 0), dst)

    if op == "Ret":
        val = 1 if ins.a is not None else 1             # load/mov + mov x0 / mov x0,#0
        return (3 + val, 0, 0)

    if op == "Alloca":
        return add((1, 0, 0), dst_cost(hd(("t", ins.dst))))

    if op == "Global":
        return add((2, 0, 0), dst_cost(hd(("t", ins.dst))))

    raise ValueError(f"Unhandled instruction {op}")


def function_cost(az: Analyzed, homes: bool):
    total = [0, 0, 0]
    for i, ins in enumerate(az.fn.body):
        total = add(total, ins_cost(az, i, ins, homes))
    return tuple(total)


# ---------------------------------------------------------------------------
# stack accesses in the real .s (for calibration)

LABEL_RE = re.compile(r"cfn_([A-Za-z_.][A-Za-z0-9_.]*)_([A-Za-z_.][A-Za-z0-9_.]*):")
FUNC_RE = re.compile(r"cfn_([A-Za-z_.][A-Za-z0-9_.]*):")


def asm_stack_counts(path: Path) -> dict[tuple[str, str], int]:
    """Count ldur/stur by (function, block label). Slot accesses in small frames use only these two."""
    out, _ = asm_counts(path)
    return out


def asm_counts(path: Path) -> tuple[dict[tuple[str, str], int], dict[tuple[str, str], int]]:
    """Return ((function, label) -> ldur/stur count, (function, label) -> total instruction count under that label)."""
    stack: dict[tuple[str, str], int] = {}
    total: dict[tuple[str, str], int] = {}
    fn = None
    lab = None
    for raw in path.read_text().splitlines():
        line = raw.strip()
        m = LABEL_RE.fullmatch(line)
        if m:
            fn, lab = m.group(1), m.group(2)
            continue
        m = FUNC_RE.fullmatch(line)
        if m:
            fn, lab = m.group(1), None
            continue
        words = line.split()
        if words and fn is not None and lab is not None and not line.startswith("."):
            total[(fn, lab)] = total.get((fn, lab), 0) + 1
            if words[0] in ("ldur", "stur"):
                stack[(fn, lab)] = stack.get((fn, lab), 0) + 1
    return stack, total


def asm_loop_stack(counts, fn: str, loop_labels: set[str]) -> int:
    return sum(v for (f, l), v in counts.items() if f == fn and l in loop_labels)


def asm_loop_inst(counts, fn: str, loop_labels: set[str]) -> int:
    return sum(v for (f, l), v in counts.items() if f == fn and l in loop_labels)


# ---------------------------------------------------------------------------
# main analysis

HOT = {
    "arith": ("main", "L1"),
    "bits": ("main", "L1"),
    "branch": ("main", "L1"),
    "calls": ("main", "L1"),
    "fib": ("fib", None),
    "list": ("walk", "L1"),
    "strscan": ("scan", "L1"),
    "matrix": ("mul", "L7"),
}


def analyze_module(path: Path, regs: int, asm: Path | None):
    mod = parse_file(path)
    rows = []
    detail = {}
    for fn_name, fn in mod.functions.items():
        row = {"fn": fn_name, "ir": len(fn.body)}
        for mode in ("name", "vreg"):
            az = analyze(fn, mode, regs)
            row[mode] = az
        rows.append(row)

    counts = None
    if asm and asm.exists():
        counts = asm_counts(asm)
    return mod, rows, counts


def is_leaf(fn) -> bool:
    return not any(ins.op in ("Call", "Syscall") for ins in fn.body)


def fmt_case(case: str, rows, counts, regs: int, leaf_only: bool = False) -> dict:
    total = {"ir": 0, "names": 0, "vregs": 0,
             "base": [0, 0, 0], "name": [0, 0, 0], "vreg": [0, 0, 0],
             "cs": 0, "spills_name": 0, "spills_vreg": 0, "peak": 0,
             "frame_base": 0, "frame_name": 0, "frame_vreg": 0}
    for r in rows:
        fn = r["name"].fn
        leaf = is_leaf(fn)
        opt = leaf or not leaf_only
        total["ir"] += r["ir"]
        azn: Analyzed = r["name"]
        azv: Analyzed = r["vreg"]
        # name count = parameters + the tNs defined by this function
        names = set()
        for i, ins in enumerate(fn.body):
            names |= tnames(ins)
        total["names"] += len(names) + len(fn.params)
        total["frame_base"] += (len(names) + len(fn.params)) * 8
        total["vregs"] += len(azv.intervals)
        total["peak"] = max(total["peak"], azn.peak, azv.peak) if opt else total["peak"]
        if opt:
            total["spills_name"] += len(azn.spills)
            total["spills_vreg"] += len(azv.spills)
            total["frame_name"] += len(azn.spills) * 8
            total["frame_vreg"] += len(azv.spills) * 8
        total["base"] = add(total["base"], function_cost(azn, homes=False))
        total["name"] = add(total["name"],
                            function_cost(azn, homes=opt))
        total["vreg"] = add(total["vreg"],
                            function_cost(azv, homes=opt))
        # callee-save save/restore: per function, 2*ceil(k/2) where k is the register count used.
        # The leaf-function increment only uses caller-saved, so it carries no such cost.
        if not leaf_only or not leaf:
            cs = 2 * math.ceil(max(azn.regs_used, azv.regs_used) / 2) if opt else 0
            total["cs"] += cs

    hot = None
    if case in HOT and counts is not None:
        fn_name, header = HOT[case]
        fn = next(r for r in rows if r["fn"] == fn_name)["name"].fn
        blocks = build_cfg(fn)
        loop = loop_blocks(blocks, header) if header else {b.id for b in blocks}
        labels = {b.label for b in blocks if b.id in loop and b.label}
        lo = {"ir": 0, "base": [0, 0, 0], "name": [0, 0, 0], "vreg": [0, 0, 0]}
        azn = next(r for r in rows if r["fn"] == fn_name)["name"]
        azv = next(r for r in rows if r["fn"] == fn_name)["vreg"]
        opt = is_leaf(fn) or not leaf_only
        for b in blocks:
            if b.id not in loop:
                continue
            for i in range(b.start, b.end):
                lo["ir"] += 1
                lo["base"] = add(lo["base"], ins_cost(azn, i, fn.body[i], False))
                lo["name"] = add(lo["name"],
                                 ins_cost(azn, i, fn.body[i], opt))
                lo["vreg"] = add(lo["vreg"],
                                 ins_cost(azv, i, fn.body[i], opt))
        stack_counts, total_counts = counts
        hot = {"fn": fn_name, "header": header, "labels": labels,
               "asm": asm_loop_stack(stack_counts, fn_name, labels),
               "asm_inst": asm_loop_inst(total_counts, fn_name, labels),
               "ir": lo["ir"], "base": lo["base"], "name": lo["name"],
               "vreg": lo["vreg"], "regs": regs}
    return {"case": case, "total": total, "hot": hot, "rows": rows}


def print_report(results: list[dict], regs: int):
    print(f"# regalloc prototype -- fixed {regs} registers per function")
    print()
    print("## Whole module (all functions)")
    print()
    print("| case | IR instruction | name | vreg | name scan spills | vreg scan spills | peak pressure "
          "| Baseline stack accesses | after name | after vreg | stack access reduction (name/vreg) "
          "| baseline instructions | after name | after vreg |")
    print("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in results:
        t = r["total"]
        base = t["base"]
        n = add(t["name"], (t["cs"], 0, 0))
        v = add(t["vreg"], (t["cs"], 0, 0))
        d_n = (base[1] + base[2]) - (n[1] + n[2])
        d_v = (base[1] + base[2]) - (v[1] + v[2])
        print(f"| {r['case']} | {t['ir']} | {t['names']} | {t['vregs']} "
              f"| {t['spills_name']} | {t['spills_vreg']} | {t['peak']} "
              f"| {base[1] + base[2]} | {n[1] + n[2]} | {v[1] + v[2]} "
              f"| {d_n} / {d_v} | {base[0]} | {n[0]} | {v[0]} |")
    print()
    print("## Hot loops (natural loops, same criteria as DISASM.md)")
    print()
    print("| case | hot region | IR instructions | actual .s instructions | actual .s ldur/stur | baseline model stack accesses "
          "| after name | after vreg | baseline instruction | after name | after vreg |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in results:
        h = r["hot"]
        if not h:
            continue
        print(f"| {r['case']} | {h['fn']}:{h['header']} | {h['ir']} "
              f"| {h['asm_inst']} | {h['asm']} | {h['base'][1] + h['base'][2]} "
              f"| {h['name'][1] + h['name'][2]} | {h['vreg'][1] + h['vreg'][2]} "
              f"| {h['base'][0]} | {h['name'][0]} | {h['vreg'][0]} |")
    print()
    print("## Objective function details")
    print()
    print("| case | function | name | vreg | interval | name spill | vreg spill | peak "
          "| name stack access | vreg stack access |")
    print("|---|---|---:|---:|---:|---:|---:|---:|---:|---:|")
    for r in results:
        if r["case"] not in HOT:
            continue
        fn_name, _ = HOT[r["case"]]
        for row in r["rows"]:
            if row["fn"] != fn_name:
                continue
            azn, azv = row["name"], row["vreg"]
            names = set()
            for ins in azn.fn.body:
                names |= tnames(ins)
            print(f"| {r['case']} | {fn_name} | {len(names)} | {len(azv.intervals)} "
                  f"| {len(azn.intervals)} | {len(azn.spills)} | {len(azv.spills)} "
                  f"| {max(azn.peak, azv.peak)} "
                  f"| {function_cost(azn, True)[1] + function_cost(azn, True)[2]} "
                  f"| {function_cost(azv, True)[1] + function_cost(azv, True)[2]} |")


def print_redefs(mods: dict[str, Module]):
    print("## Duplicate definition (loop variable / branch merge)")
    print()
    for case, fn_name in (("list", "walk"), ("strscan", "scan"), ("matrix", "mul")):
        mod = mods.get(case)
        if mod is None:
            continue
        fn = mod.functions.get(fn_name)
        if fn is None:
            continue
        counts: dict[tuple, int] = {}
        for ins in fn.body:
            for d in tnames(ins):
                counts[d] = counts.get(d, 0) + 1
        multi = sorted((k, v) for k, v in counts.items() if v > 1)
        print(f"- **{case}.{fn_name}**: {sum(counts.values())} definitions in total, "
              f"{len(counts)} distinct tN; duplicate definitions: {len(multi)}:"
              f"{', '.join(f't{k[1]}×{v}' for k, v in multi)}")
    print()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ir", required=True, help="Directory containing 8 <case>.ir files")
    ap.add_argument("--asm", default=None, help="Directory containing 8 <case>.s files")
    ap.add_argument("--regs", type=int, default=10)
    ap.add_argument("--cases", default="list,strscan,matrix")
    ap.add_argument("--leaf-only", action="store_true",
                    help="Optimize only leaf functions with no calls or syscalls (criterion for the first increment)")
    args = ap.parse_args()

    ir_dir = Path(args.ir)
    asm_dir = Path(args.asm) if args.asm else None
    cases = [c.strip() for c in args.cases.split(",") if c.strip()]
    results = []
    mods: dict[str, Module] = {}
    for case in cases:
        path = ir_dir / f"{case}.ir"
        if not path.exists():
            print(f"skip {case} (missing {path})")
            continue
        asm = asm_dir / f"{case}.s" if asm_dir else None
        mod, rows, counts = analyze_module(path, args.regs, asm)
        mods[case] = mod
        results.append(fmt_case(case, rows, counts, args.regs, args.leaf_only))

    print_report(results, args.regs)
    print_redefs(mods)


if __name__ == "__main__":
    main()
