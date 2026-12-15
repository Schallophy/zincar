"""irparse.py — a read-only parser for zincar IR text, for analysis (spike prototype, not product).

It is not a replacement for ir/model.py: no validation, no printer, no semantics; it just cuts
the `--emit=ir` output into "function → instruction → operand", so the allocator can do CFG/liveness.

Operands are represented as (kind, num):
    ("t", 3)   t3      (one value name per function, may be redefined — not SSA)
    ("p", 1)   p1      (function parameter, defined once)
    ("i", -7)  immediate
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path


T = "t"
P = "p"
I = "i"

VAL_RE = r"(?:t\d+|p\d+|-?\d+)"
OP_RE = r"(?:<<|>>|<=|>=|==|!=|[-+*/%&|^<>])"

RE_FN = re.compile(r"fn\s+([A-Za-z_.][A-Za-z0-9_.]*)\s*\(([^)]*)\)\s*:")
RE_LABEL = re.compile(r"([A-Za-z_.][A-Za-z0-9_.]*):")
RE_CONST = re.compile(rf"t(\d+)\s*=\s*(-?\d+)")
RE_BINOP = re.compile(rf"t(\d+)\s*=\s*({VAL_RE})\s*({OP_RE})\s*({VAL_RE})")
RE_COPY = re.compile(rf"t(\d+)\s*=\s*({VAL_RE})")
RE_LOAD = re.compile(rf"t(\d+)\s*=\s*(load1|load)\s*\[\s*({VAL_RE})\s*\+\s*(-?\d+)\s*\]")
RE_ALLOCA = re.compile(r"t(\d+)\s*=\s*alloca\s+(-?\d+)")
RE_GLOBAL = re.compile(r"t(\d+)\s*=\s*global\s+([A-Za-z_.][A-Za-z0-9_.]*)")
RE_STORE = re.compile(rf"(store1|store)\s*\[\s*({VAL_RE})\s*\+\s*(-?\d+)\s*\]\s*=\s*({VAL_RE})")
RE_BR = re.compile(r"br\s+" + VAL_RE + r"\s*,\s*([A-Za-z_.][A-Za-z0-9_.]*)\s*,\s*([A-Za-z_.][A-Za-z0-9_.]*)")
RE_JMP = re.compile(r"jmp\s+([A-Za-z_.][A-Za-z0-9_.]*)")
RE_RET = re.compile(rf"ret(?:\s+({VAL_RE}))?")
RE_CALL = re.compile(
    rf"(?:t(\d+)\s*=\s*)?(call|syscall)\s+([A-Za-z_.][A-Za-z0-9_.]*)\s*\(([^)]*)\)"
)


@dataclass(frozen=True)
class Val:
    kind: str
    num: int

    def __str__(self) -> str:
        return f"{self.kind}{self.num}" if self.kind != I else str(self.num)

    @property
    def is_reg_name(self) -> bool:
        return self.kind in (T, P)


def parse_val(text: str) -> Val:
    text = text.strip()
    if text[0] in "tp":
        return Val(text[0], int(text[1:]))
    return Val(I, int(text))


@dataclass
class Ins:
    op: str                     # one of the 13 IR ops (Const/Copy/...); Label is its own class
    dst: int | None = None      # only a tN result; no result = None
    a: Val | None = None
    b: Val | None = None
    imm: int = 0
    width: int = 8
    target: str | None = None
    target2: str | None = None
    name: str | None = None     # label name / call name / data symbol
    args: tuple[Val, ...] = ()
    line: int = 0

    @property
    def text(self) -> str:
        return self.op


@dataclass
class Function:
    name: str
    params: tuple[int, ...]
    body: list[Ins] = field(default_factory=list)
    labels: dict[str, int] = field(default_factory=dict)


@dataclass
class Module:
    functions: dict[str, Function] = field(default_factory=dict)


def _parse_inst(line: str, lineno: int) -> Ins:
    m = RE_LABEL.fullmatch(line)
    if m:
        return Ins("Label", name=m.group(1), line=lineno)

    m = RE_LOAD.fullmatch(line)
    if m:
        return Ins("Load", dst=int(m.group(1)),
                   width=1 if m.group(2) == "load1" else 8,
                   a=parse_val(m.group(3)), imm=int(m.group(4)), line=lineno)

    m = RE_STORE.fullmatch(line)
    if m:
        return Ins("Store", width=1 if m.group(1) == "store1" else 8,
                   a=parse_val(m.group(2)), imm=int(m.group(3)),
                   b=parse_val(m.group(4)), line=lineno)

    m = RE_CALL.fullmatch(line)
    if m:
        dst = int(m.group(1)) if m.group(1) is not None else None
        args = tuple(parse_val(x) for x in m.group(4).split(",") if x.strip())
        return Ins("Call" if m.group(2) == "call" else "Syscall",
                   dst=dst, name=m.group(3), args=args, line=lineno)

    m = RE_ALLOCA.fullmatch(line)
    if m:
        return Ins("Alloca", dst=int(m.group(1)), imm=int(m.group(2)), line=lineno)

    m = RE_GLOBAL.fullmatch(line)
    if m:
        return Ins("Global", dst=int(m.group(1)), name=m.group(2), line=lineno)

    m = RE_BR.fullmatch(line)
    if m:
        return Ins("Branch", a=parse_val(line.split()[1].rstrip(",")),
                   target=m.group(1), target2=m.group(2), line=lineno)

    m = RE_JMP.fullmatch(line)
    if m:
        return Ins("Jump", target=m.group(1), line=lineno)

    m = RE_RET.fullmatch(line)
    if m:
        return Ins("Ret", a=parse_val(m.group(1)) if m.group(1) else None, line=lineno)

    m = RE_BINOP.fullmatch(line)
    if m:
        return Ins("Binop", dst=int(m.group(1)), a=parse_val(m.group(2)),
                   name=m.group(3), b=parse_val(m.group(4)), line=lineno)

    m = RE_CONST.fullmatch(line)
    if m:
        return Ins("Const", dst=int(m.group(1)), imm=int(m.group(2)), line=lineno)

    m = RE_COPY.fullmatch(line)
    if m:
        return Ins("Copy", dst=int(m.group(1)), a=parse_val(m.group(2)), line=lineno)

    raise ValueError(f"line {lineno}: unrecognized IR: {line!r}")


def parse_text(text: str) -> Module:
    mod = Module()
    fn: Function | None = None
    for lineno, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("data "):
            continue
        # The IR text itself allows no comments; a # is only tolerated in free text outside a function.
        m = RE_FN.fullmatch(line)
        if m:
            params = tuple(int(x.strip()[1:]) for x in m.group(2).split(",") if x.strip())
            fn = Function(m.group(1), params)
            mod.functions[fn.name] = fn
            continue
        if fn is None:
            raise ValueError(f"line {lineno}: instruction appears outside the function: {line!r}")
        ins = _parse_inst(line, lineno)
        if ins.op == "Label":
            if ins.name in fn.labels:
                raise ValueError(f"line {lineno}: duplicate label {ins.name}")
            fn.labels[ins.name] = len(fn.body)
        fn.body.append(ins)
    return mod


def parse_file(path: str | Path) -> Module:
    return parse_text(Path(path).read_text())


def defs_of(ins: Ins) -> list[int]:
    """The tN name defined by this instruction (parameters are not included - they are defined only once at the function entry)."""
    if ins.op in ("Const", "Copy", "Binop", "Load", "Alloca", "Global"):
        return [ins.dst]
    if ins.op in ("Call", "Syscall") and ins.dst is not None:
        return [ins.dst]
    return []


def uses_of(ins: Ins) -> list[Val]:
    if ins.op == "Copy":
        return [ins.a]
    if ins.op == "Binop":
        return [ins.a, ins.b]
    if ins.op == "Load":
        return [ins.a]
    if ins.op == "Store":
        return [ins.a, ins.b]
    if ins.op == "Branch":
        return [ins.a]
    if ins.op == "Ret":
        return [ins.a] if ins.a is not None else []
    if ins.op in ("Call", "Syscall"):
        return list(ins.args)
    return []


def val_names(ins: Ins) -> list[int]:
    """All tN names read by this instruction (argument pN handled separately)."""
    return [v.num for v in uses_of(ins) if v.kind == T]
