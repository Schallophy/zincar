"""The zincar intermediate representation (IR).

Three design constraints — break any one of them and it is no longer a neutral "waist":

1. **It knows no machine.** No registers, no stack frames, no word size, no calling convention.
   Once `rax` appears, this IR can serve only one backend.
2. **It knows no source.** No `if` / `while` / `for`, only labels and jumps.
   Once `while` appears, the frontend has to special-case it for lowering and the backend has to learn it again.
3. **It knows no people.** The names are only `tN` (temporaries) and `pN` (parameters), no `user_count`.
   A variable name belongs to the debugger, not to the IR.

It is not SSA: a loop variable is assigned over and over. That is deliberate —
three-address code already expresses everything; the gain of SSA (easier optimisation) waits for an optimizer.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field


class IRParseError(Exception):
    """The IR text cannot be parsed."""


# ---------------------------------------------------------------- values

@dataclass(frozen=True)
class Val:
    """One operand: a temporary tN, an argument pN, or an immediate.

    The IR holds only these three. No variables, no addresses, no types — the type is guaranteed by the
    frontend (it knows whether this is i32 or i64); the IR does not care.
    """

    kind: str          # "tmp" | "arg" | "imm"
    n: int

    def __post_init__(self):
        if self.kind not in ("tmp", "arg", "imm"):
            raise ValueError(f"Invalid value kind: {self.kind!r}")

    def __str__(self) -> str:
        if self.kind == "tmp":
            return f"t{self.n}"
        if self.kind == "arg":
            return f"p{self.n}"
        return str(self.n)


def tmp(n: int) -> Val:
    return Val("tmp", n)


def arg(n: int) -> Val:
    return Val("arg", n)


def imm(n: int) -> Val:
    return Val("imm", n)


# ---------------------------------------------------------------- instructions
#
# Thirteen of them. Each one corresponds to one or more machine instructions in a backend, with no exception.
# Before adding one, ask: can the existing forms express it? If they can, do not add it — every addition
# costs every backend another branch.
#
# The three added in v0.2 (Alloca / Global / Syscall) all have the same reason: **the compiler must be able
# to read and write files and to output**. Without them zincar cannot write zincar — this is not a supplement
# to a feature gap but a precondition of self-hosting. Each cannot be expressed with the ten forms already
# there: an alloca is not arithmetic, static data is not a constant, a syscall is not a function call.

@dataclass(frozen=True)
class Const:
    """t0 = 42"""
    dst: int
    value: int


@dataclass(frozen=True)
class Copy:
    """t0 = t1"""
    dst: int
    src: Val


@dataclass(frozen=True)
class Binop:
    """t0 = t1 + t2"""
    dst: int
    op: str
    a: Val
    b: Val


@dataclass(frozen=True)
class Load:
    """t0 = load[t1 + 8]      (width=8, the default)
       t0 = load1[t1 + 0]     (width=1, takes one byte, zero-extended)"""
    dst: int
    base: Val
    offset: int
    width: int = 8


@dataclass(frozen=True)
class Store:
    """store[t0 + 8] = t1     (width=8, the default)
       store1[t0 + 0] = t1   (width=1, writes only the lowest byte)"""
    base: Val
    offset: int
    src: Val
    width: int = 8


# The width is not a new instruction, it is an argument of the same instruction. The reason for adding it:
# the compiler must handle strings by byte — reading one character with an 8-byte load drags in seven bytes.
WIDTHS = (1, 2, 4, 8)


@dataclass(frozen=True)
class Label:
    """L0:"""
    name: str


@dataclass(frozen=True)
class Jump:
    """jmp L0"""
    target: str


@dataclass(frozen=True)
class Branch:
    """br t0, L1, L2   — a non-zero condition goes to then, otherwise to else"""
    cond: Val
    then_: str
    else_: str


@dataclass(frozen=True)
class Call:
    """t0 = call fib(t1, t2)"""
    dst: int | None
    fn: str
    args: tuple[Val, ...]


@dataclass(frozen=True)
class Ret:
    """ret t0"""
    value: Val | None


@dataclass(frozen=True)
class Alloca:
    """t0 = alloca 32   — a block of size bytes of writable memory, t0 being its address

    The size must be a compile-time constant. Reason: it decides the size of the stack frame, and the frame
    has to be fixed on entry to the function. A dynamically sized allocation (a VLA) would push this layer
    of complexity into every backend, for a capability nothing on the self-hosting path needs.
    """
    dst: int
    size: int


@dataclass(frozen=True)
class Global:
    """t0 = global .str0   -- the address of static data (some symbol in the module's data section)"""
    dst: int
    name: str


@dataclass(frozen=True)
class Syscall:
    """t0 = syscall write(t1, t2, t3)

    The name is a **symbol name**, not a number. The number is a platform detail: write is 1 on Linux
    x86-64 and 64 on AArch64. The IR recognises only the name; each backend looks the number up in its own
    table — that is what keeps the IR ignorant of "which kernel this is".

    The list is a closed set. `stat` is the first **normalized primitive**: it travels as a
    syscall instruction, but its result is the 32-byte record defined in spec §3.11 (mode, size,
    mtime sec/nsec), and each backend fills it from the target's own stat structure. `getdents`
    is the second: the kernel's raw dirent records are rewritten into the packed
    `[namelen][type][name][NUL]` stream defined in spec §3.11. `getcwd` is the third: on Linux
    it is the kernel call, on macOS it is the composite `open(".")` + `fcntl(F_GETPATH)`
    + `close`. The memory pair maps to the target's anonymous-memory APIs.
    """
    dst: int | None
    name: str
    args: tuple[Val, ...]


SYS_NAMES = ("read", "write", "open", "close", "exit", "fork", "execve",
             "wait4", "pipe", "dup2", "getpid", "stat", "getdents", "getcwd", "create",
             "rename", "mem_alloc", "mem_free", "lock_open", "monotonic_ns",
             "open_append", "sleep_ms", "open_dir", "realtime", "set_cloexec",
             "create_exclusive", "local_tcp_open", "local_tcp_step", "unlink")

INSTRUCTION_TYPES = (Const, Copy, Binop, Load, Store, Label, Jump, Branch,
                     Call, Ret, Alloca, Global, Syscall)

BINOPS = frozenset({
    "+", "-", "*", "/", "%",
    "&", "|", "^", "<<", ">>",
    "<", "<=", ">", ">=", "==", "!=",
    "u64.ushr", "u64.udiv", "u64.urem", "u64.ult",
    "f64.add", "f64.sub", "f64.mul", "f64.div",
    "f64.lt", "f64.le", "f64.gt", "f64.ge", "f64.eq", "f64.ne",
    "f64.i64", "f64.to_i64.in_range", "f64.sqrt",
    "f32.add", "f32.sub", "f32.mul", "f32.div",
    "f32.lt", "f32.le", "f32.gt", "f32.ge", "f32.eq", "f32.ne",
    "f32.i64", "f32.to_i64.in_range", "f32.from_f64", "f64.from_f32",
})


# ---------------------------------------------------------------- functions and modules

@dataclass
class Func:
    name: str
    params: int
    body: list


@dataclass
class Module:
    """funcs keeps the insertion order = the source order, so printing is never jumbled.

    data is the static data segment: symbol name → bytes. The string literals live here.
    In the IR it is **module level**, not an instruction — because its layout must not be decided by the
    execution path: a string used only on one side of a branch still occupies data-segment space.
    """
    funcs: dict
    data: dict = field(default_factory=dict)


# ---------------------------------------------------------------- text -> data

_FN_RE = re.compile(r"^fn\s+([\w.]+)\s*\(([^)]*)\)\s*:$")
_LABEL_RE = re.compile(r"^(\w+):$")
_DST_RE = re.compile(r"^t(\d+)\s*=\s*(.+)$")
_CALL_RE = re.compile(r"^call\s+([\w.]+)\s*\((.*)\)$")
_LOAD_RE = re.compile(r"^load(\d)?\[([tp]\d+)\s*\+\s*(-?\d+)\]$")
_STORE_RE = re.compile(r"^store(\d)?\[([tp]\d+)\s*\+\s*(-?\d+)\]\s*=\s*(.+)$")
_BR_RE = re.compile(r"^br\s+([tp]\d+)\s*,\s*(\w+)\s*,\s*(\w+)$")
_JMP_RE = re.compile(r"^jmp\s+(\w+)$")
_RET_RE = re.compile(r"^ret(?:\s+(.+))?$")
_DATA_RE = re.compile(r'^data\s+(\.\w+)\s+"(.*)"$')
_ALLOCA_RE = re.compile(r"^alloca\s+(\d+)$")
_GLOBAL_RE = re.compile(r"^global\s+(\.\w+)$")
_SYS_RE = re.compile(r"^syscall\s+(\w+)\s*\((.*)\)$")


# ---------------------------------------------------------------- string escapes
#
# The printing rule is "as is when possible, \xNN otherwise". The parser accepts all the common escapes.
# The asymmetry is deliberate: printing goes down one path, so a round trip is stable; the parser is the
# one widened, because people write IR by hand.

_ESC_IN = {"n": 10, "t": 9, "r": 13, "0": 0, "\\": 92, '"': 34}
_UNESCAPED = {10, 9, 13}


def esc_value(c: str) -> int | None:
    """The byte an escape character stands for; None when unrecognised.

    The lexer judges "as soon as it scans it", the unescape function judges "afterwards"; the order differs
    but the table must be the same — so the table stays in _ESC_IN alone.
    """
    return _ESC_IN.get(c)


def esc_repr(c: str) -> str:
    """Render an "offending character" as pure ASCII.

    Diagnostic messages must always be ASCII (a Chinese prefix aside): the two implementations write to
    stderr with UTF-8 and with raw bytes respectively, and any raw byte inserted makes them diverge. So
    what is printable is written as is, and everything else becomes \\xNN.
    """
    o = ord(c)
    if 0x20 <= o < 0x7F:
        return "\\" + c
    return f"\\x{o:02x}"


def unescape(s: str) -> bytes:
    out = bytearray()
    i = 0
    while i < len(s):
        c = s[i]
        if c != "\\":
            # One character is one byte (the caller decodes as latin-1). Do not use encode("utf-8"):
            # it re-encodes a "byte" above 0x80 into two bytes, and the source stops being byte-transparent.
            o = ord(c)
            if o > 0xFF:
                raise IRParseError("String contains a non-byte character (caller must decode as latin-1)")
            out.append(o)
            i += 1
            continue
        i += 1
        if i >= len(s):
            raise IRParseError("The string ends with a single backslash")
        c = s[i]
        if c == "x":
            h = s[i + 1:i + 3]
            if len(h) != 2 or any(k not in "0123456789abcdefABCDEF" for k in h):
                raise IRParseError(f"invalid \\x escape: \\x{h}")
            out.append(int(h, 16))
            i += 3
            continue
        v = esc_value(c)
        if v is None:
            raise IRParseError(f"Unknown escape: {esc_repr(c)}")
        out.append(v)
        i += 1
    return bytes(out)


def escape(b: bytes) -> str:
    out = []
    for x in b:
        if x == 92:
            out.append("\\\\")
        elif x == 34:
            out.append('\\"')
        elif x in _UNESCAPED:
            out.append({10: "\\n", 9: "\\t", 13: "\\r"}[x])
        elif 0x20 <= x < 0x7F:
            out.append(chr(x))
        else:
            out.append(f"\\x{x:02x}")
    return "".join(out)


def parse_val(tok: str) -> Val:
    tok = tok.strip()
    if len(tok) > 1 and tok[0] in "tp" and tok[1:].isdigit():
        return Val("tmp" if tok[0] == "t" else "arg", int(tok[1:]))
    try:
        v = int(tok, 10)
    except ValueError:
        raise IRParseError(f"Cannot parse operand: {tok!r}")
    # An immediate is i64. An out-of-range literal is not "more expressive", it is what the backend cannot
    # encode — rejecting it here beats overflowing later in a mov.
    if not -(2 ** 63) <= v < 2 ** 63:
        raise IRParseError(f"integer literal out of i64 range: {tok}")
    return Val("imm", v)


def _i64(text: str, what: str) -> int:
    """Every integer in the IR is i64; out of range is rejected, and both implementations must agree."""
    v = int(text, 10)
    if not -(2 ** 63) <= v < 2 ** 63:
        raise IRParseError(f"{what} exceeds i64 range: {text}")
    return v


def _width(g) -> int:
    w = int(g) if g else 8
    if w not in WIDTHS:
        raise IRParseError(f"unsupported access width {w} (only 1, 2, 4 and 8)")
    return w


def _parse_inst(line: str):
    m = _BR_RE.match(line)
    if m:
        return Branch(parse_val(m[1]), m[2], m[3])

    m = _JMP_RE.match(line)
    if m:
        return Jump(m[1])

    m = _RET_RE.match(line)
    if m:
        return Ret(parse_val(m[1]) if m[1] else None)

    m = _STORE_RE.match(line)
    if m:
        return Store(parse_val(m[2]), _i64(m[3], "offset"), parse_val(m[4]), _width(m[1]))

    # A call or a syscall without a return value. They have no `tN =` prefix and must be matched
    # separately, otherwise `call foo()` falls through to _DST_RE below and reports "unknown instruction".
    m = _CALL_RE.match(line)
    if m:
        raw = m[2].strip()
        return Call(None, m[1], tuple(parse_val(x) for x in raw.split(",")) if raw else ())

    m = _SYS_RE.match(line)
    if m:
        raw = m[2].strip()
        return Syscall(None, m[1], tuple(parse_val(x) for x in raw.split(",")) if raw else ())

    m = _DST_RE.match(line)
    if not m:
        raise IRParseError(f"Unknown instruction: {line!r}")

    dst, rhs = int(m[1]), m[2].strip()

    m2 = _CALL_RE.match(rhs)
    if m2:
        raw = m2[2].strip()
        args = tuple(parse_val(x) for x in raw.split(",")) if raw else ()
        return Call(dst, m2[1], args)

    m2 = _SYS_RE.match(rhs)
    if m2:
        raw = m2[2].strip()
        args = tuple(parse_val(x) for x in raw.split(",")) if raw else ()
        return Syscall(dst, m2[1], args)

    m2 = _ALLOCA_RE.match(rhs)
    if m2:
        return Alloca(dst, _i64(m2[1], "alloca size"))

    m2 = _GLOBAL_RE.match(rhs)
    if m2:
        return Global(dst, m2[1])

    m2 = _LOAD_RE.match(rhs)
    if m2:
        return Load(dst, parse_val(m2[2]), _i64(m2[3], "offset"), _width(m2[1]))

    parts = rhs.split()
    if len(parts) == 3 and parts[1] in BINOPS:
        return Binop(dst, parts[1], parse_val(parts[0]), parse_val(parts[2]))
    if len(parts) == 1:
        v = parse_val(parts[0])
        return Const(dst, v.n) if v.kind == "imm" else Copy(dst, v)

    raise IRParseError(f"Unable to parse rvalue: {rhs!r}")


def parse(text: str) -> Module:
    funcs: dict = {}
    data: dict = {}
    cur: Func | None = None

    def close(f: Func) -> None:
        """Do the structural check when leaving a function body; errors are located at the function, not the whole file."""
        if not isinstance(f.body[-1], (Ret, Jump)):
            # Enforcing this makes "the execution reached the end of the function without returning"
            # impossible in any implementation. Otherwise the interpreter would raise and the backend would
            # append mov rax,0; ret, and one IR would have two behaviours — then it is no longer a "waist".
            #
            # A Jump at the end is allowed: a function like `while (1) {}` legitimately does not return.
            raise IRParseError(
                f"The last instruction of function {f.name} must be ret or jmp (cannot fall off the end of the function)")
        names = [i.name for i in f.body if isinstance(i, Label)]
        if len(names) != len(set(names)):
            raise IRParseError(f"duplicate label in function {f.name}")
        defined = set(names)
        for ins in f.body:
            for tgt in ((ins.target,) if isinstance(ins, Jump)
                        else (ins.then_, ins.else_) if isinstance(ins, Branch)
                        else ()):
                if tgt not in defined:
                    raise IRParseError(f"Function {f.name} references undefined label {tgt}")

    for lineno, raw in enumerate(text.splitlines(), 1):
        # The data line is handled before everything else and the # comment is **not** stripped — a string
        # may hold a '#', and the zincar compiler itself has to handle text like "#include".
        if raw.lstrip().startswith("data "):
            m = _DATA_RE.match(raw.strip())
            if not m:
                raise IRParseError(
                    f'line {lineno}: data line format must be data .name "content"')
            sym = m[1]
            if sym in data:
                raise IRParseError(f"line {lineno}: duplicate definition of data symbol {sym}")
            try:
                data[sym] = unescape(m[2])
            except IRParseError as e:
                raise IRParseError(f"line {lineno}: {e}") from None
            continue

        line = raw.split("#", 1)[0].rstrip()
        if not line.strip():
            continue
        stripped = line.strip()

        m = _FN_RE.match(stripped)
        if m:
            if cur is not None and not cur.body:
                raise IRParseError(f"Line {lineno}: function {cur.name} is empty")
            name, raw_params = m[1], m[2].strip()
            if name in funcs:
                raise IRParseError(f"Line {lineno}: duplicate definition of function {name}")
            if raw_params:
                idx = [int(x.strip()[1:]) for x in raw_params.split(",")]
                if idx != list(range(len(idx))):
                    raise IRParseError(f"Line {lineno}: arguments must be numbered consecutively from p0")
                params = len(idx)
            else:
                params = 0
            cur = Func(name, params, [])
            funcs[name] = cur
            continue

        if cur is None:
            raise IRParseError(f"Line {lineno}: instruction appears outside any function")

        m = _LABEL_RE.match(stripped)
        if m:
            cur.body.append(Label(m[1]))
            continue

        try:
            cur.body.append(_parse_inst(stripped))
        except IRParseError as e:
            raise IRParseError(f"line {lineno}: {e}") from None

    if not funcs:
        raise IRParseError("The file contains no functions")

    for f in funcs.values():
        close(f)

    # The three checks — Syscall, Global and width — go last so that cross-function errors such as "an
    # undefined symbol" are reported only after the whole file has been read.
    for f in funcs.values():
        for ins in f.body:
            if isinstance(ins, Syscall) and ins.name not in SYS_NAMES:
                raise IRParseError(
                    f"Function {f.name}: unknown syscall {ins.name!r}"
                    f"(only allowed: {', '.join(SYS_NAMES)})")
            if isinstance(ins, Syscall):
                arity = {"mem_alloc": 1, "mem_free": 2}.get(ins.name)
                if arity is not None and len(ins.args) != arity:
                    raise IRParseError(f"Function {f.name}: wrong memory syscall arity")
            if isinstance(ins, Global) and ins.name not in data:
                raise IRParseError(f"Function {f.name}: references undefined data symbol {ins.name}")

    return Module(funcs, data)


# ---------------------------------------------------------------- data -> text

def fmt_inst(ins) -> str:
    if isinstance(ins, Label):
        return f"{ins.name}:"
    if isinstance(ins, Jump):
        return f"  jmp {ins.target}"
    if isinstance(ins, Branch):
        return f"  br {ins.cond}, {ins.then_}, {ins.else_}"
    if isinstance(ins, Ret):
        return "  ret" + (f" {ins.value}" if ins.value is not None else "")
    if isinstance(ins, Store):
        w = "" if ins.width == 8 else str(ins.width)
        return f"  store{w}[{ins.base} + {ins.offset}] = {ins.src}"
    if isinstance(ins, Const):
        return f"  t{ins.dst} = {ins.value}"
    if isinstance(ins, Copy):
        return f"  t{ins.dst} = {ins.src}"
    if isinstance(ins, Binop):
        return f"  t{ins.dst} = {ins.a} {ins.op} {ins.b}"
    if isinstance(ins, Load):
        w = "" if ins.width == 8 else str(ins.width)
        return f"  t{ins.dst} = load{w}[{ins.base} + {ins.offset}]"
    if isinstance(ins, Alloca):
        return f"  t{ins.dst} = alloca {ins.size}"
    if isinstance(ins, Global):
        return f"  t{ins.dst} = global {ins.name}"
    if isinstance(ins, Call):
        a = ", ".join(str(x) for x in ins.args)
        head = f"t{ins.dst} = " if ins.dst is not None else ""
        return f"  {head}call {ins.fn}({a})"
    if isinstance(ins, Syscall):
        a = ", ".join(str(x) for x in ins.args)
        head = f"t{ins.dst} = " if ins.dst is not None else ""
        return f"  {head}syscall {ins.name}({a})"
    raise TypeError(f"Unknown instruction type: {type(ins).__name__}")


def to_text(mod: Module) -> str:
    out = []
    for sym, blob in mod.data.items():
        out.append(f'data {sym} "{escape(blob)}"')
    if out:
        out.append("")
    for i, f in enumerate(mod.funcs.values()):
        if i:
            out.append("")
        ps = ", ".join(f"p{j}" for j in range(f.params))
        out.append(f"fn {f.name}({ps}):")
        out.extend(fmt_inst(ins) for ins in f.body)
    return "\n".join(out) + "\n"


def stats(mod: Module) -> str:
    n_func = len(mod.funcs)
    n_inst = sum(len(f.body) for f in mod.funcs.values())
    n_data = sum(len(b) for b in mod.data.values())
    return f"{n_func} functions, {n_inst} instructions, {n_data} bytes of data"
