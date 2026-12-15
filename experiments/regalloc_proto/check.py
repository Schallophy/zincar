"""check.py — self-check of the analysis layer (not a test suite, a guardrail for the spike).

What it checks:
  1. every successor edge of the CFG lands on a block with a defined label;
  2. every "value use" has a reaching definition (vreg mode; this doubles as the uninitialized-read check);
  3. the name and vreg allocations give the same "register or stack slot" decision for
     every operand/result (holds for this repo's IR shapes; a mismatch is only printed, never a
     failure — it is data, not a contract);
  4. analyzing the same input twice gives identical decisions (determinism).

Usage:
    python3.12 experiments/regalloc_proto/check.py /tmp/regalloc-ir
"""

from __future__ import annotations

import sys
from pathlib import Path

from irparse import parse_file
from regalloc import analyze, build_cfg, tnames, uses


def homes(az, fn) -> list[tuple]:
    out = []
    for i, ins in enumerate(fn.body):
        for d in tnames(ins):
            out.append(("d", i, d, az.home_def(i, d) is not None))
        for u in uses(ins):
            out.append(("u", i, u, az.home_use(i, u) is not None))
    return out


def check_module(path: Path, regs: int) -> tuple[int, int, int]:
    mod = parse_file(path)
    fns = 0
    used_values = 0
    divergent = 0
    for name, fn in mod.functions.items():
        blocks = build_cfg(fn)
        if not blocks:
            continue
        fns += 1
        for b in blocks:
            for s in b.succ:
                if not (0 <= s < len(blocks)):
                    raise AssertionError(f"{path.name}:{name}: invalid successor {s}")
        azn = analyze(fn, "name", regs)
        azv = analyze(fn, "vreg", regs)       # uninitialized values raise here
        used_values += len(azn.intervals)
        an = homes(azn, fn)
        av = homes(azv, fn)
        if len(an) != len(av):
            raise AssertionError(f"{path.name}:{name}: operand access counts differ")
        bad = [x for x in zip(an, av) if x[0][3] != x[1][3]]
        if bad:
            divergent += 1
            if divergent <= 3:
                print(f"  {name}: {len(bad)} operands have different reg/spill decisions"
                      f"(intervals {len(azn.intervals)} vs {len(azv.intervals)})")
        if homes(analyze(fn, "name", regs), fn) != an:
            raise AssertionError(f"{path.name}:{name}: allocation indeterminate")
    return fns, used_values, divergent


def main() -> int:
    d = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/regalloc-ir")
    regs = int(sys.argv[2]) if len(sys.argv) > 2 else 8
    total_fns = total_vals = total_div = 0
    files = sorted(d.glob("*.ir"))
    if not files:
        print(f"No {d}/*.ir found")
        return 2
    for f in files:
        fns, vals, div = check_module(f, regs)
        total_fns += fns
        total_vals += vals
        total_div += div
        print(f"  {f.name}: {fns} functions / {vals} values / divergence {div}")
    print(f"Total: {len(files)} IRs, {total_fns} functions, {total_vals} values, "
          f"name-vreg mismatches in {total_div} functions")
    print("CFG/reaching definitions/determinism check passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
