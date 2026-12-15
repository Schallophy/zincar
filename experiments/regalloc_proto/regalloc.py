"""regalloc.py — two linear scans over non-SSA IR (a spike prototype).

Two representations:

  name  — one "storage location" per tN/pN. This corresponds literally to the current
           backend's kfind slot model: all definitions of the same tN write the same
           location and every use reads it. live range = the union of all definitions/uses on the line.

  vreg  — one virtual register per definition (site = (name, defining instruction index)),
           then a "reaching definition" binding for each use, merging the several definitions
           that meet at the same use (union-find). This is the minimal approach (a): no SSA, no phi.

Both eventually run the same kind of linear scan: sort by start, expire, spill the one ending last.
The registers are a fixed callee-saved pool (by default x19..x28 = 10 of them).
"""

from __future__ import annotations

import typing
from dataclasses import dataclass, field

from irparse import (
    Function, Ins, P, T,
    defs_of, uses_of,
)

TERM = ("Jump", "Branch", "Ret")


# ---------------------------------------------------------------------------
# CFG

@dataclass
class Block:
    id: int
    start: int              # instruction index (inclusive)
    end: int                # instruction index (exclusive)
    label: str | None = None
    succ: list[int] = field(default_factory=list)
    pred: list[int] = field(default_factory=list)


def valkey(v) -> tuple[str, int]:
    return (v.kind, v.num)


def tnames(ins: Ins) -> set[tuple[str, int]]:
    return {("t", d) for d in defs_of(ins) if d is not None}


def uses(ins: Ins) -> set[tuple[str, int]]:
    return {valkey(v) for v in uses_of(ins) if v.kind in (T, P)}


def build_cfg(fn: Function) -> list[Block]:
    n = len(fn.body)
    if n == 0:
        return []
    leaders = {0}
    for i, ins in enumerate(fn.body):
        if ins.op == "Label":
            leaders.add(i)
        elif ins.op in TERM and i + 1 < n:
            leaders.add(i + 1)
    starts = sorted(leaders)
    blocks: list[Block] = []
    for k, s in enumerate(starts):
        e = starts[k + 1] if k + 1 < len(starts) else n
        label = fn.body[s].name if fn.body[s].op == "Label" else None
        blocks.append(Block(k, s, e, label))
    label_to_block = {b.label: b.id for b in blocks if b.label is not None}
    for b in blocks:
        last = fn.body[b.end - 1]
        if last.op == "Jump":
            succ = [label_to_block[last.target]]
        elif last.op == "Branch":
            succ = [label_to_block[last.target], label_to_block[last.target2]]
        elif last.op == "Ret":
            succ = []
        else:
            succ = [b.id + 1] if b.id + 1 < len(blocks) else []
        b.succ = sorted(set(succ))
        for s in b.succ:
            blocks[s].pred.append(b.id)
    return blocks


def loop_blocks(blocks: list[Block], header_label: str) -> set[int]:
    """Natural loop: the header + the blocks reachable backwards from the **back edges**,

    without going through the header. Back edges are identified via dominance (the header
    dominates that block); otherwise a block jumping into the header from outside (the preheader
    """
    header = next(b for b in blocks if b.label == header_label)
    dom = {b.id: {b.id} for b in blocks}
    all_ids = {b.id for b in blocks}
    dom[blocks[0].id] = {blocks[0].id}
    changed = True
    while changed:
        changed = False
        for b in blocks[1:] if len(blocks) > 1 else []:
            preds = b.pred
            if not preds:
                continue
            inter = set(all_ids)
            for p in preds:
                inter &= dom[p]
            new = {b.id} | inter
            if new != dom[b.id]:
                dom[b.id] = new
                changed = True
    latches = [b for b in blocks
               if header.id in b.succ and header.id in dom[b.id]]
    loop = {header.id}
    stack = [b.id for b in latches]
    while stack:
        b = stack.pop()
        if b == header.id or b in loop:
            continue
        loop.add(b)
        stack.extend(blocks[b].pred)
    return loop


# ---------------------------------------------------------------------------
# liveness (shared by name / vreg mode: the key is the "value identity")

Key = typing.Union[tuple, int]


def liveness(fn: Function, blocks: list[Block],
             def_at, use_at) -> dict[int, set[Key]]:
    """def_at(i, ins) / use_at(i, ins) return the set of keys defined/used by that instruction.

    Returns live_before[instruction index]: the values still live before the instruction runs
    and read later. The interval endpoints are taken from it directly.
    """
    bdefs = {b.id: set() for b in blocks}
    buses = {b.id: set() for b in blocks}
    for b in blocks:
        for i in range(b.start, b.end):
            ins = fn.body[i]
            for u in use_at(i, ins):
                if u not in bdefs[b.id]:
                    buses[b.id].add(u)
            bdefs[b.id] |= def_at(i, ins)

    live_in = {b.id: set() for b in blocks}
    live_out = {b.id: set() for b in blocks}
    changed = True
    while changed:
        changed = False
        for b in reversed(blocks):
            out = set()
            for s in b.succ:
                out |= live_in[s]
            inn = buses[b.id] | (out - bdefs[b.id])
            if out != live_out[b.id] or inn != live_in[b.id]:
                live_out[b.id] = out
                live_in[b.id] = inn
                changed = True

    live_before: list[set[Key]] = [set() for _ in fn.body]
    for b in blocks:
        live = set(live_out[b.id])
        for i in range(b.end - 1, b.start - 1, -1):
            ins = fn.body[i]
            live_before[i] = set(live)
            live = use_at(i, ins) | (live - def_at(i, ins))
    return live_before


# ---------------------------------------------------------------------------
# intervals / linear scan

@dataclass
class Interval:
    key: Key
    start: int
    end: int
    reg: int | None = None       # None = spilled (stays in a stack slot)
    defs: int = 1
    uses: int = 0                # number of reads in the whole interval (a proxy for spill cost)

    @property
    def spilled(self) -> bool:
        return self.reg is None


def _is_param(key) -> bool:
    """The key may be (\"p\", n) (name mode) or ((\"p\", n), site) (vreg mode)."""
    if not isinstance(key, tuple) or len(key) != 2:
        return False
    head = key[0]
    if isinstance(head, tuple):
        return head[0] == "p"
    return head == "p"


def linear_scan(intervals: list[Interval], nregs: int) -> tuple[list[Interval], int]:
    """Sort by start point, spill the interval that "ends last". Returns (intervals, peak pressure).

    Parameters pN are never spill candidates: their interval starts at the function entry and usually
    covers the whole loop, so evicting one costs a load per iteration. Better spill a short-lived temp.
    """
    ivs = sorted(intervals, key=lambda x: (x.start, x.end, str(x.key)))
    active: list[Interval] = []
    peak = 0
    for iv in ivs:
        # An interval whose end is >= the current start still counts as "overlapping" (sharing needs strict).
        active = [a for a in active if a.end >= iv.start]
        busy = {a.reg for a in active if a.reg is not None}
        free = [r for r in range(nregs) if r not in busy]
        if free:
            iv.reg = free[0]
            active.append(iv)
        else:
            cand = [a for a in active
                    if a.reg is not None and not _is_param(a.key)]
            # Spill the interval that "ends last" (classic linear scan); on a tie, sacrifice the one read least.
            # The "sacrifice by read count" heuristic was tried: at 7 registers it evicts an outer
            # loop variable and the hot loop gains 30 stack accesses — read count is not execution frequency.
            victim = max(cand, key=lambda a: (a.end, -a.uses, str(a.key))) if cand else None
            if victim is not None and victim.end > iv.end:
                iv.reg = victim.reg
                victim.reg = None
                active.remove(victim)
                active.append(iv)
            else:
                iv.reg = None
        peak = max(peak, sum(1 for a in active if a.end >= iv.start))
    return ivs, peak


def name_intervals(fn: Function, live_before: list[set[Key]]) -> list[Interval]:
    first_def: dict[Key, int] = {}
    first_live: dict[Key, int] = {}
    def_count: dict[Key, int] = {}
    use_count: dict[Key, int] = {}
    last_live: dict[Key, int] = {}
    for i, ins in enumerate(fn.body):
        for d in tnames(ins):
            first_def.setdefault(d, i)
            def_count[d] = def_count.get(d, 0) + 1
        for u in uses(ins):
            use_count[u] = use_count.get(u, 0) + 1
    for i, live in enumerate(live_before):
        for k in live:
            first_live.setdefault(k, i)
            if i > last_live.get(k, -1):
                last_live[k] = i
    out: list[Interval] = []
    for k, d in first_def.items():
        # A name on a loop back edge may be "live first and textually defined later" (used in the
        # header, defined in the latch), so the start is the smaller of the definition point and the
        start = min(d, first_live.get(k, d))
        out.append(Interval(k, start, max(d, last_live.get(k, d)),
                            defs=def_count[k], uses=use_count.get(k, 0)))
    for p in fn.params:
        k = ("p", p)
        if k in last_live:
            out.append(Interval(k, -1, last_live[k], defs=1,
                                uses=use_count.get(k, 0)))
    return out


# ---------------------------------------------------------------------------
# approach (a): per-def vreg + reaching definition binding (union-find)

class UF:
    def __init__(self):
        self.parent: dict[tuple, tuple] = {}

    def add(self, x: tuple) -> None:
        self.parent.setdefault(x, x)

    def find(self, x: tuple) -> tuple:
        p = self.parent
        root = x
        while p[root] != root:
            root = p[root]
        while p[x] != root:
            p[x], x = root, p[x]
        return root

    def union(self, a: tuple, b: tuple) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return
        # Stability: the smaller one in textual order becomes the root, so the output is reproducible.
        if (ra[0], ra[1]) <= (rb[0], rb[1]):
            self.parent[rb] = ra
        else:
            self.parent[ra] = rb


def reaching_defs(fn: Function, blocks: list[Block]):
    """Forward reaching definitions. Returns (use_binding[(i,key)] = set(sites), uf).

    site = (("t", n), defining instruction index); a parameter site = (("p", n), -1).
    """
    def transfer(state: set[tuple]) -> set[tuple]:
        s = set(state)
        for i in range(b.start, b.end):
            ins = fn.body[i]
            for d in tnames(ins):
                s = {x for x in s if x[0] != d}
                s.add((d, i))
        return s

    in_state: dict[int, set[tuple]] = {b.id: set() for b in blocks}
    out_state: dict[int, set[tuple]] = {b.id: set() for b in blocks}
    entry = blocks[0].id
    init_params = {(("p", p), -1) for p in fn.params}
    changed = True
    while changed:
        changed = False
        for b in blocks:
            inn = set(init_params) if b.id == entry else set()
            for p in b.pred:
                inn |= out_state[p]
            out = transfer(inn)
            if inn != in_state[b.id] or out != out_state[b.id]:
                in_state[b.id], out_state[b.id] = inn, out
                changed = True

    uf = UF()
    binding: dict[tuple[int, tuple], frozenset[tuple]] = {}
    for b in blocks:
        state = set(in_state[b.id])
        for i in range(b.start, b.end):
            ins = fn.body[i]
            for u in uses(ins):
                sites = frozenset(x for x in state if x[0] == u)
                binding[(i, u)] = sites
                for s in sites:
                    uf.add(s)
                if sites:
                    first = sorted(sites, key=str)[0]
                    for s in sites:
                        uf.union(first, s)
            for d in tnames(ins):
                state = {x for x in state if x[0] != d}
                site = (d, i)
                uf.add(site)
                state.add(site)
    return binding, uf


@dataclass
class Analyzed:
    fn: Function
    blocks: list[Block]
    live_before: list[set]
    intervals: list[Interval]
    peak: int
    mode: str
    vreg_def: dict | None = None     # (i, ("t",n)) -> vreg root
    vreg_use: dict | None = None     # (i, ("t"/"p",n)) -> vreg root
    uf: UF | None = None

    @property
    def spills(self) -> list[Interval]:
        return [iv for iv in self.intervals if iv.reg is None]

    @property
    def regs_used(self) -> int:
        return len({iv.reg for iv in self.intervals if iv.reg is not None})

    def home_use(self, i: int, key) -> int | None:
        """home of the operand after allocation: register number or None (stack slot)."""
        if self.mode == "name":
            for iv in self.intervals:
                if iv.key == key:
                    return iv.reg
            return None
        sites = find_binding_use(self, i, key)
        root = self.uf.find(sorted(sites, key=str)[0]) if sites else None
        return self.home_of_vreg(root)

    def home_of_vreg(self, root) -> int | None:
        for iv in self.intervals:
            if iv.key == root:
                return iv.reg
        return None

    def home_def(self, i: int, key) -> int | None:
        if self.mode == "name":
            for iv in self.intervals:
                if iv.key == key:
                    return iv.reg
            return None
        root = self.vreg_def[(i, key)]
        return self.home_of_vreg(root)


def find_binding_use(az: Analyzed, i: int, key):
    # Look it up directly in the use binding table (already stored at construction time).
    return az.bindings.get((i, key), frozenset())


def analyze(fn: Function, mode: str, nregs: int) -> Analyzed:
    blocks = build_cfg(fn)
    if mode == "name":
        live_before = liveness(fn, blocks,
                              lambda i, ins: tnames(ins),
                              lambda i, ins: uses(ins))
        ivs, peak = linear_scan(name_intervals(fn, live_before), nregs)
        return Analyzed(fn, blocks, live_before, ivs, peak, "name")

    binding, uf = reaching_defs(fn, blocks)
    vreg_def: dict[tuple[int, tuple], tuple] = {}
    vreg_use: dict[tuple[int, tuple], tuple] = {}
    defcount: dict[tuple, int] = {}
    for i, ins in enumerate(fn.body):
        for d in tnames(ins):
            root = uf.find((d, i))
            vreg_def[(i, d)] = root
            defcount[root] = defcount.get(root, 0) + 1
    for i in range(len(fn.body)):
        for u in uses(fn.body[i]):
            sites = binding[(i, u)]
            if not sites:
                raise ValueError(f"{fn.name}:{fn.body[i].line}: uninitialized value {u}")
            vreg_use[(i, u)] = uf.find(sorted(sites, key=str)[0])

    def def_at(i, ins):
        return {vreg_def[(i, ("t", d))] for d in defs_of(ins) if d is not None}

    def use_at(i, ins):
        return {vreg_use[(i, u)] for u in uses(ins)}

    live_before = liveness(fn, blocks, def_at, use_at)

    first_def: dict[Key, int] = {}
    last_live: dict[Key, int] = {}
    ucount: dict[Key, int] = {}
    for i, live in enumerate(live_before):
        for k in live:
            first_def.setdefault(k, i)
            last_live[k] = i
    for i, ins in enumerate(fn.body):
        for d in def_at(i, ins):
            first_def[d] = min(first_def.get(d, i), i)
            last_live.setdefault(d, max(i, first_def[d]))
        for u in use_at(i, ins):
            ucount[u] = ucount.get(u, 0) + 1
    out: list[Interval] = []
    for k in set(first_def) | set(last_live):
        s = first_def.get(k, last_live.get(k, 0))
        e = max(last_live.get(k, s), s)
        out.append(Interval(k, s, e, defs=defcount.get(k, 1),
                            uses=ucount.get(k, 0)))
    ivs, peak = linear_scan(out, nregs)
    az = Analyzed(fn, blocks, live_before, ivs, peak, "vreg",
                  vreg_def, vreg_use, uf)
    az.bindings = binding                       # type: ignore[attr-defined]
    return az
