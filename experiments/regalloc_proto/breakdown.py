"""breakdown.py — classify the stack accesses of a hot loop by "is the value confined to one block".

Purpose: answer the open question in spec/optimizer.md §8.2 — should register allocation start from
"intra-block stack slot promotion"? If most stack accesses in a hot loop come from values
carried across blocks or around the loop, intra-block promotion gets only the small share: not first.

The counting measure is "one load / one store of the slot model":
  * every operand read = 1 stack read;
  * every tN result = 1 stack write (without the x0 cache / single-use elision).
"""

from __future__ import annotations

import sys
from pathlib import Path

from irparse import T, P, parse_file
from regalloc import build_cfg, loop_blocks, tnames, uses

HOT = {
    "arith": ("main", "L1"),
    "bits": ("main", "L1"),
    "branch": ("main", "L1"),
    "calls": ("main", "L1"),
    "fib": ("fib", None),
    "list": ("walk", "L1"),
    "matrix": ("mul", "L7"),
    "strscan": ("scan", "L1"),
}


def block_of(blocks, i):
    for b in blocks:
        if b.start <= i < b.end:
            return b.id
    raise ValueError(i)


def run(case_dir: Path, cases: list[str]):
    print("| case | hot region | stack accesses (model) | same-block value accesses | cross-block value accesses | same-block ratio |")
    print("|---|---|---:|---:|---:|---:|")
    for case in cases:
        fn_name, header_label = HOT[case]
        mod = parse_file(case_dir / f"{case}.ir")
        fn = mod.functions[fn_name]
        blocks = build_cfg(fn)
        loop = loop_blocks(blocks, header_label) if header_label else {b.id for b in blocks}
        # which blocks each name appears in
        where: dict[tuple, set[int]] = {}
        for i, ins in enumerate(fn.body):
            b = block_of(blocks, i)
            for k in tnames(ins):
                where.setdefault(k, set()).add(b)
            for k in uses(ins):
                where.setdefault(k, set()).add(b)
        same = cross = 0
        for b in blocks:
            if b.id not in loop:
                continue
            for i in range(b.start, b.end):
                ins = fn.body[i]
                for k in uses(ins):
                    if len(where[k]) == 1:
                        same += 1
                    else:
                        cross += 1
                for k in tnames(ins):
                    if len(where[k]) == 1:
                        same += 1
                    else:
                        cross += 1
        total = same + cross
        pct = f"{100 * same / total:.0f}%" if total else "-"
        print(f"| {case} | {fn_name}:{header_label} | {total} | {same} | {cross} | {pct} |")


if __name__ == "__main__":
    d = Path(sys.argv[1] if len(sys.argv) > 1 else "/tmp/regalloc-ir")
    cs = sys.argv[2].split(",") if len(sys.argv) > 2 else sorted(HOT)
    run(d, cs)
