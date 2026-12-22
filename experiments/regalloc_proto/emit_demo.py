"""emit_demo.py — turn the allocation into an "emission plan" table (illustrative, not assemblable).

This is not a backend: it writes no .s, handles no prologue/ABI, assembles no labels. It answers one:
**after allocation, which ldur/stur are left in the hot loop?** For every IR instruction it gives:
  * the approximate emission of the current slot model (load→compute→store);
  * the emission plan after allocation (operands use the home register directly);
and the stack access counts on both sides.

Usage:
    python3.12 emit_demo.py /tmp/regalloc-ir/list.ir walk L1 --regs 10
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from irparse import I, T, parse_file
from regalloc import analyze, build_cfg, loop_blocks, uses

POOLS = {
    "callee": [f"x{i}" for i in range(19, 29)],       # full-function allocation (10)
    "caller": ["x8", "x10", "x11", "x12", "x13", "x14", "x15", "x16"],  # leaf increment (8)
}


def name_of(v):
    return f"{v.kind}{v.num}" if v.kind != I else str(v.num)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("ir")
    ap.add_argument("fn")
    ap.add_argument("header", nargs="?", default=None)
    ap.add_argument("--regs", type=int, default=10)
    ap.add_argument("--pool", choices=POOLS, default="callee")
    args = ap.parse_args()

    mod = parse_file(args.ir)
    fn = mod.functions[args.fn]
    az = analyze(fn, "name", args.regs)
    blocks = build_cfg(fn)
    loop = loop_blocks(blocks, args.header) if args.header else {b.id for b in blocks}
    regs = POOLS[args.pool]
    if args.regs != len(regs):
        regs = regs[: args.regs] if args.regs <= len(regs) else regs

    def R(i, key):
        h = az.home_use(i, key) if key is not None else None
        return regs[h] if h is not None else None

    def D(i, dst):
        h = az.home_def(i, ("t", dst))
        return regs[h] if h is not None else None

    print(f"# {args.fn}:{args.header}  pool={args.pool} regs={len(regs)}")
    print()
    print("| IR | name home | emit after allocation (illustrative) | stack access |")
    print("|---|---|---|---:|")

    for b in blocks:
        if b.id not in loop:
            continue
        for i in range(b.start, b.end):
            ins = fn.body[i]
            if ins.op == "Label":
                print(f"| `{ins.name}:` | | label | 0 |")
                continue
            homes = []
            lines = []
            stack = 0

            def opnd(v):
                nonlocal stack
                k = (v.kind, v.num) if v.kind in (T, "p") else None
                if k is None:
                    return f"#{v.num}"
                reg = R(i, k)
                if reg:
                    homes.append(f"{name_of(v)}={reg}")
                    return reg
                homes.append(f"{name_of(v)}=slot")
                stack += 1
                return f"slot({name_of(v)})"

            if ins.op == "Const":
                rd = D(i, ins.dst)
                if rd:
                    homes.append(f"t{ins.dst}={rd}")
                    lines.append(f"mov {rd}, #{ins.imm}")
                else:
                    homes.append(f"t{ins.dst}=slot")
                    stack += 1
                    lines.append(f"mov x0, #{ins.imm}; stur x0, slot(t{ins.dst})")
            elif ins.op == "Copy":
                a = opnd(ins.a)
                rd = D(i, ins.dst)
                if rd:
                    homes.append(f"t{ins.dst}={rd}")
                    lines.append(f"mov {rd}, {a}" if a != rd else f"; {rd} is already the source")
                else:
                    homes.append(f"t{ins.dst}=slot")
                    stack += 1
                    lines.append(f"stur {a}, slot(t{ins.dst})")
            elif ins.op == "Binop":
                rd = D(i, ins.dst)
                a = opnd(ins.a)
                bb = opnd(ins.b)
                if rd:
                    homes.append(f"t{ins.dst}={rd}")
                    if ins.name in ("<", "<=", ">", ">=", "==", "!="):
                        lines.append(f"cmp {a}, {bb}; cset {rd}, {ins.name}")
                    elif ins.name == "%":
                        lines.append(f"sdiv x0, {a}, {bb}; msub {rd}, x0, {bb}, {a}")
                    else:
                        lines.append(f"{ins.name} {rd}, {a}, {bb}")
                else:
                    homes.append(f"t{ins.dst}=slot")
                    stack += 1
                    lines.append(f"...computed into x0...; stur x0, slot(t{ins.dst})")
            elif ins.op == "Load":
                base = opnd(ins.a)
                rd = D(i, ins.dst)
                ld = "ldrb" if ins.width == 1 else "ldr"
                if rd:
                    homes.append(f"t{ins.dst}={rd}")
                    lines.append(f"{ld} {rd}, [{base}, #{ins.imm}]")
                else:
                    homes.append(f"t{ins.dst}=slot")
                    stack += 1
                    lines.append(f"{ld} x0, [{base}, #{ins.imm}]; stur x0, slot(t{ins.dst})")
            elif ins.op == "Store":
                base = opnd(ins.a)
                src = opnd(ins.b)
                st = "strb" if ins.width == 1 else "str"
                lines.append(f"{st} {src}, [{base}, #{ins.imm}]")
            elif ins.op == "Branch":
                c = opnd(ins.a)
                stack += 0
                lines.append(f"cbnz {c}, {ins.target}; b {ins.target2}")
            elif ins.op == "Jump":
                lines.append(f"b {ins.target}")
            elif ins.op == "Call":
                homes.append("Move arguments to x0..x7")
                lines.append(f"bl {ins.name}")
            elif ins.op == "Syscall":
                lines.append(f"svc → {ins.name}")
            elif ins.op == "Ret":
                lines.append("restore + ret")
            elif ins.op == "Alloca":
                rd = D(i, ins.dst)
                lines.append(f"Address fetch → {rd or 'slot'}")
                if rd is None:
                    stack += 1
            elif ins.op == "Global":
                rd = D(i, ins.dst)
                lines.append(f"adrp/add → {rd or 'slot'}")
                if rd is None:
                    stack += 1
            else:
                lines.append(ins.op)

            print(f"| `{ins.op}` | {', '.join(homes) or '-'} | {'<br>'.join(lines)} | {stack} |")

    spills = [iv for iv in az.intervals if iv.reg is None]
    acts = [iv for iv in az.intervals if iv.reg is not None]
    print()
    print(f"Allocation: intervals {len(az.intervals)}, in registers {len(acts)}, spills {len(spills)};"
          f"peak {az.peak}")
    if spills:
        print("Overflow value:" + ", ".join(
            f"{k[0]}{k[1]}" if isinstance(k, tuple) else str(k) for k in (iv.key for iv in spills)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
