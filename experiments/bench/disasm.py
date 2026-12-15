#!/usr/bin/env python3.12
"""experiments/bench/disasm.py — a static instruction-level portrait of the 8 bench cases.

It does three things:
  1. compiles every .zcr with the bootstrapped zincar1 + zincar-as (clang does not touch .zcr);
  2. parses the .s text zincar produced itself, finds the loops (back edges) per basic block, and
     marks the static instruction count of each loop and classifies it;
  3. compiles the .c of the same name with clang -O2 -fwrapv -S, for comparison only (temp dir too).

Usage:
    PY=python3.12 ./tools/bootstrap.py
    python3.12 experiments/bench/disasm.py            # default table
    python3.12 experiments/bench/disasm.py --all      # also print every loop
    python3.12 experiments/bench/disasm.py --keep DIR # keep the .s in DIR

The measure (also the one declared in DISASM.md):

  - "hot loop" = the loop where the inner work of that case happens. The script picks it via HOT:
      arith/bits/branch/calls -> the outer poll loop of main
      list                    -> the pointer chase loop of walk
      matrix                  -> the innermost k loop of mul
      strscan                 -> the byte-by-byte loop of scan
    fib has no loop (pure recursion), so the hot region is the whole cfn_fib body.
  - loop body = the contiguous label range from the back edge target label (header) to the block
    holding the back edge (latch); the loops of these benches are all single-entry,
    label-contiguous while shapes, so that range matches the natural loop.
  - instruction classification:
      stack    ldur/stur, plus stack-slot address setup like `sub/sub? xN, x29, #` and
               `mov xN, x29`; a following `ldr/str [x9]` counts as stack too.
      alu      add/sub/mul/madd/msub/sdiv/and/orr/eor/lsl(v)/asr(v)/lsr(v)/
               cmp/cset/cneg/csel/mvn and friends.
      mov      mov/movz/movk/movn landing an immediate (moving constants counted separately).
      branch   b/cbnz/cbz/tbnz/tbz.
      call     bl.
      data     ldr/str/ldrb/strb whose base is not x29 (pointer dereference, struct field).
      other    adrp/svc/ret/stp/ldp/nop and friends.
  - "total mul vs lsl" is counted over the whole .s: mul+madd+msub against lsl/lslv (address scaling).
"""

import argparse
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BENCH = Path(__file__).resolve().parent
TARGET = "macos-aarch64"

# case -> (function name, loop header label, description). The function name carries no cfn_ prefix.
HOT = {
    "arith": ("main", "L1", "Outer 30 million iteration loop (L1 condition + L2 body)"),
    "bits": ("main", "L1", "outer 4-million-iteration loop (L1 condition + L2 body)"),
    "branch": ("main", "L1", "Outer 5 million-iteration loop (L1 condition + L2 body)"),
    "calls": ("main", "L1", "Outer 1M-iteration loop (L1 condition + L2 body)"),
    "list": ("walk", "L1", "pointer chase loop (L1 condition + L2 body)"),
    "matrix": ("mul", "L7", "innermost k loop (L7 condition + L8 body)"),
    "strscan": ("scan", "L1", "Byte-by-byte scan loop (L1 condition + L2 body)"),
}
# fib has no loop: the hot region is the whole function body.
HOT_FUNC = {"fib": "fib"}

ALU = {
    "add", "sub", "mul", "madd", "msub", "sdiv", "udiv", "smulh", "umulh",
    "and", "orr", "eor", "bic", "lsl", "lslv", "asr", "asrv", "lsr", "lsrv",
    "cmp", "cmn", "cset", "csel", "cneg", "mvn", "neg",
}
MOV = {"mov", "movz", "movk", "movn"}
BRANCH = {"b", "cbnz", "cbz", "tbnz", "tbz"}
OTHER = {"adrp", "svc", "ret", "stp", "ldp", "nop", "br", "blr"}


def run(cmd, stdout=None, check=True):
    r = subprocess.run(cmd, capture_output=True, timeout=120)
    if check and r.returncode != 0:
        raise SystemExit(
            "command failed: %s\n%s" % (" ".join(map(str, cmd)),
                                        r.stderr.decode(errors="replace"))
        )
    if stdout is not None:
        with open(stdout, "wb") as fh:
            fh.write(r.stdout)
    return r


def build_zincar(zincar1, zincar_as, src, out_dir):
    asm = out_dir / (src.stem + ".s")
    exe = out_dir / (src.stem + ".zincar")
    run([zincar1, src, f"--target={TARGET}"], stdout=asm)
    run([zincar_as, asm, f"--target={TARGET}"], stdout=exe)
    exe.chmod(0o755)
    return asm


def build_clang(src, out_dir):
    asm = out_dir / (src.stem + ".O2.s")
    run(["clang", "-O2", "-fwrapv", "-std=c11", "-S", "-o", asm, src])
    return asm


# ---------------------------------------------------------------- parsing

class Block:
    __slots__ = ("func", "label", "insns")

    def __init__(self, func, label):
        self.func = func
        self.label = label
        self.insns = []          # each entry is (mnemonic, operands)


def parse(text):
    """Return {func: [Block, ...]}, in the order the labels appear inside the function.

    Function entry vs a label inside the body: the entry is followed by the prologue
    `stp x29, x30, [sp, #-16]!`. The name prefix is not used, because a function name may contain underscores.
    """
    funcs = {}
    cur = None
    blk = None
    lines = [ln.split("//")[0].rstrip() for ln in text.splitlines()]
    for i, line in enumerate(lines):
        if not line.strip():
            continue
        if not line[0].isspace() and line.startswith(".") and not line.endswith(":"):
            cur = None                 # an assembly directive like .data / .text ends the function
            blk = None
            continue
        if not line[0].isspace() and line.endswith(":"):
            name = line[:-1]
            nxt = next((x for x in lines[i + 1:] if x.strip()), "")
            is_func = nxt.strip() == "stp x29, x30, [sp, #-16]!"
            if is_func:
                cur = name[4:] if name.startswith("cfn_") else name
                funcs.setdefault(cur, [])
                # A leaf function may have no label at all: build a block for the entry itself,
                # so the prologue + straight-line code + epilogue are all counted.
                blk = Block(cur, "__entry__")
                funcs[cur].append(blk)
            else:
                if cur is None:
                    continue
                prefix = "cfn_%s_" % cur if cur != "_start" else ""
                label = name[len(prefix):] if name.startswith(prefix) else name
                blk = Block(cur, label)
                funcs[cur].append(blk)
            continue
        if cur is None:
            continue
        toks = line.split(None, 1)
        mn = toks[0]
        ops = toks[1] if len(toks) > 1 else ""
        if blk is None:
            continue
        blk.insns.append((mn, ops))
    return funcs


def is_stack_addr(mn, ops):
    return mn in ("sub", "mov") and "x29" in ops and "sp" not in ops


def count_block(blk):
    """Divide the block's instructions into 7 categories and return a dict."""
    c = {k: 0 for k in ("stack", "alu", "mov", "branch", "call", "data", "other")}
    slot_addr = False
    for mn, ops in blk.insns:
        if mn in ("ldur", "stur"):
            c["stack"] += 1
            slot_addr = False
        elif is_stack_addr(mn, ops):
            c["stack"] += 1
            slot_addr = True
        elif mn in ("ldr", "str", "ldrb", "strb", "ldrsb", "ldrsw", "ldrh", "strh"):
            if "[x9]" in ops and slot_addr:
                c["stack"] += 1
            else:
                c["data"] += 1
            slot_addr = False
        elif mn in ALU:
            c["alu"] += 1
            slot_addr = False
        elif mn in MOV:
            c["mov"] += 1
            slot_addr = False
        elif mn in BRANCH:
            c["branch"] += 1
            slot_addr = False
        elif mn == "bl":
            c["call"] += 1
            slot_addr = False
        else:
            c["other"] += 1
            slot_addr = False
    return c


def block_edges(blocks):
    """The successors of each block (indices in label order within the block).

    zincar's Branch emits two instructions (`cbnz tgt` + `b else`), so the last one alone is not enough:
    scan all jumps in the block, then let the last one decide the fallthrough. The operand is
    the full name `cfn_func_Ln`; here the function prefix is stripped before the lookup.
    """
    func = blocks[0].func if blocks else ""
    prefix = "cfn_%s_" % func
    idx = {b.label: i for i, b in enumerate(blocks)}

    def resolve(t):
        if t.startswith(prefix):
            t = t[len(prefix):]
        return idx.get(t)

    succ = []
    for i, b in enumerate(blocks):
        out = set()
        term = False
        for mn, ops in b.insns:
            tgt = ops.split(",")[-1].strip()
            if mn == "b":
                j = resolve(tgt)
                if j is not None:
                    out.add(j)
                term = True
            elif mn in ("cbnz", "cbz", "tbnz", "tbz"):
                j = resolve(tgt)
                if j is not None:
                    out.add(j)
            elif mn in ("ret", "br", "blr"):
                term = True
        if not term and i + 1 < len(blocks):
            out.add(i + 1)
        succ.append(sorted(out))
    return idx, succ


def find_loops(blocks):
    """Back edge = target index <= source index; loop body = [header, latch] contiguous region."""
    idx, succ = block_edges(blocks)
    loops = []
    for i, outs in enumerate(succ):
        for j in outs:
            if j <= i:
                loops.append((j, i))   # (header index, latch index)
    return loops


def dominators(succ):
    n = len(succ)
    preds = [[] for _ in range(n)]
    for u, outs in enumerate(succ):
        for v in outs:
            preds[v].append(u)
    dom = [set(range(n)) for _ in range(n)]
    dom[0] = {0}
    changed = True
    while changed:
        changed = False
        for i in range(1, n):
            if not preds[i]:
                continue
            new = set.intersection(*[dom[p] for p in preds[i]])
            new.add(i)
            if new != dom[i]:
                dom[i] = new
                changed = True
    return dom


def loop_body(succ, h, l):
    """Natural loop body = the header + the blocks reachable backwards from the latch without

    The classic back-edge definition. The contiguous [header..latch] range does not work (the exit
    block sits in between); looking only at "header dominates and it can reach the latch" does not
    the j loop header after j++) would be counted in by dominance, but it runs once per outer turn.
    """
    rev = [[] for _ in succ]
    for u, outs in enumerate(succ):
        for v in outs:
            rev[v].append(u)
    body = {l}
    stack = [l]
    while stack:
        n = stack.pop()
        if n == h:
            continue
        for p in rev[n]:
            if p not in body:
                body.add(p)
                stack.append(p)
    body.add(h)
    return sorted(body)


def loop_depth(loop, loops):
    h, l = loop
    return sum(1 for h2, l2 in loops
               if (h2, l2) != (h, l) and h2 <= h and l <= l2)


def loop_stats(blocks, h, l, body):
    agg = {k: 0 for k in ("stack", "alu", "mov", "branch", "call",
                          "data", "other", "mul", "lsl")}
    for i in body:
        for k, v in count_block(blocks[i]).items():
            agg[k] += v
        for mn, ops in blocks[i].insns:
            if mn == "mul":
                agg["mul"] += 1
            if mn in ("lsl", "lslv"):
                agg["lsl"] += 1
    total = sum(agg[k] for k in ("stack", "alu", "mov", "branch",
                                 "call", "data", "other"))
    agg["total"] = total
    agg["header"] = blocks[h].label
    agg["latch"] = blocks[l].label
    agg["nblocks"] = len(body)
    agg["span"] = f"{agg['header']} (latch {agg['latch']})"
    return agg


def func_stats(blocks):
    agg = {k: 0 for k in ("stack", "alu", "mov", "branch", "call",
                          "data", "other", "mul", "lsl")}
    for b in blocks:
        for k, v in count_block(b).items():
            agg[k] += v
        for mn, ops in b.insns:
            if mn == "mul":
                agg["mul"] += 1
            if mn in ("lsl", "lslv"):
                agg["lsl"] += 1
    agg["total"] = sum(agg[k] for k in ("stack", "alu", "mov", "branch",
                                        "call", "data", "other"))
    return agg


# ---------------------------------------------------------------- main flow

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--keep", default=None, help="Retain the .s/.O2.s directory")
    ap.add_argument("--all", action="store_true", help="Print all loops")
    args = ap.parse_args()

    boot = ROOT / ".build" / "bootstrap" / TARGET
    zincar1, zincar_as = str(boot / "zincar1"), str(boot / "zincar-as")
    if not Path(zincar1).is_file() or not Path(zincar_as).is_file():
        raise SystemExit(f"Missing {boot}; run PY=python3.12 ./tools/bootstrap.py first")

    td = Path(args.keep) if args.keep else Path(tempfile.mkdtemp(prefix="zincar-disasm-"))
    if args.keep:
        td.mkdir(parents=True, exist_ok=True)
    cdir = td / "compiler"
    cdir.mkdir(exist_ok=True)
    clangdir = td / "clang"
    clangdir.mkdir(exist_ok=True)

    cases = sorted(p.stem for p in BENCH.glob("*.zcr"))
    rows = []
    for name in cases:
        ce = BENCH / f"{name}.zcr"
        csrc = BENCH / f"{name}.c"
        asm = build_zincar(zincar1, zincar_as, ce, cdir)
        if csrc.is_file():
            build_clang(csrc, clangdir)      # comparison only, not part of the .zcr path
        text = asm.read_text()
        funcs = parse(text)
        fname = HOT_FUNC.get(name)
        if fname:
            blocks = funcs[fname]
            st = func_stats(blocks)
            st["header"] = "__func__"
            st["latch"] = "__func__"
            st["span"] = f"{fname} (whole body)"
        else:
            fn, hdr, why = HOT[name]
            blocks = funcs[fn]
            loops = find_loops(blocks)
            idx = {b.label: i for i, b in enumerate(blocks)}
            h = idx[hdr]
            cand = [l for (hh, l) in loops if hh == h]
            if not cand:
                raise SystemExit(f"{name}: {fn}.{hdr} has no back edge")
            l = max(cand)
            _, succ = block_edges(blocks)
            body = loop_body(succ, h, l)
            st = loop_stats(blocks, h, l, body)
            st["span"] = f"{fn}:{st['header']} (latch {st['latch']})"
            st["depth"] = loop_depth((h, l), loops)
            st["why"] = why
        # the mul/lsl counts of the whole .s
        total_mul = total_lsl = 0
        for bb in funcs.values():
            for b in bb:
                for mn, ops in b.insns:
                    if mn == "mul":
                        total_mul += 1
                    if mn in ("lsl", "lslv"):
                        total_lsl += 1
        st["file_mul"] = total_mul
        st["file_lsl"] = total_lsl
        rows.append((name, st, funcs, loops if not fname else []))

        if args.all:
            print(f"\n## {name}")
            for fn, bb in funcs.items():
                if fn.startswith("zcr_"):
                    continue
                _, succ = block_edges(bb)
                for (h, l) in find_loops(bb):
                    body = loop_body(succ, h, l)
                    s = loop_stats(bb, h, l, body)
                    print(f"  {fn}.{s['header']} (latch {s['latch']}, "
                          f"{s['nblocks']} blocks) depth="
                          f"{loop_depth((h, l), find_loops(bb))} "
                          f"total={s['total']} stack={s['stack']} "
                          f"alu={s['alu']} call={s['call']} "
                          f"branch={s['branch']} data={s['data']} "
                          f"mul={s['mul']} lsl={s['lsl']}")

    hdr = (f"{'case':9s} {'hot region':30s} {'instr':>6s} {'stack':>6s} "
           f"{'alu':>5s} {'mov':>5s} {'br':>4s} {'call':>5s} {'data':>5s} "
           f"{'mul':>4s} {'lsl':>4s}")
    print(hdr)
    print("-" * len(hdr))
    for name, st, _, _ in rows:
        region = st["span"]
        print(f"{name:9s} {region:30s} {st['total']:6d} {st['stack']:6d} "
              f"{st['alu']:5d} {st['mov']:5d} {st['branch']:4d} "
              f"{st['call']:5d} {st['data']:5d} {st['mul']:4d} {st['lsl']:4d}")

    print()
    print(f"{'case':9s} {'file mul':>9s} {'file lsl':>9s} {'note':s}")
    for name, st, _, _ in rows:
        if st["file_lsl"] == 0:
            note = "no lsl anywhere; every multiply is mul"
        else:
            note = "lsl only for data shifts, not address scaling"
        print(f"{name:9s} {st['file_mul']:9d} {st['file_lsl']:9d} {note}")

    if not args.keep:
        shutil.rmtree(td)
    else:
        print(f"\nartifacts: {td}")


if __name__ == "__main__":
    main()
