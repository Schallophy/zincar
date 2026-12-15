"""IR → AArch64 assembly text (macOS native arm64).

This is the second implementation of the x86_64 backend, deliberately kept the same shape: every parameter and
temporary occupies one 8-byte stack slot, each IR instruction goes "read the stack → compute → write the stack", no register allocation.

**Its position after the freeze**: this is the arm64 backend's **reference implementation / cold-start
bootstrap**, not the daily iteration path. The real backend is `compiler/backend_arm64.zcr`; after 2026-12 the
Python side only compiles `seed/`, and this file no longer follows zincar's new optimisations. Its value
kept is: a byte-identical reference, a differential comparison baseline, and the input for re-baselining `seed/`.

The output is written by `asm0/arm64asm.py`; the real AArch64 assembler is in `compiler/as.zcr`.

The target is named `macos-aarch64` and not `macos-arm64`: the canonical name in ELF/AArch64 is aarch64
while Apple's cputype is also called ARM64, and the two names denote the same instruction set.
"""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from limits.limits import STACK_BYTES
from ir.model import (
    Alloca, Binop, Branch, Call, Const, Copy, Global, Jump, Label, Load,
    Module, Ret, Store, Syscall, escape,
)


class BackendError(Exception):
    """This IR is beyond the capability of the current backend."""


TARGETS = ("macos-aarch64",)

# AArch64 SysV/Darwin: the first 8 integer arguments go in x0..x7, the return value in x0. The 9th and
# beyond go on the stack, reclaimed by the caller.
ARG_REGS = [f"x{i}" for i in range(8)]
NREG_ARGS = len(ARG_REGS)

# The syscall on Darwin arm64: x16 = the BSD number (**no** 0x2000000 prefix), `svc #0x80` enters the
# kernel; on failure C=1 and x0 = a positive errno.
SYS_NUM = {"read": 3, "write": 4, "open": 5, "close": 6, "exit": 1,
           "mmap": 197, "fork": 2, "execve": 59, "wait4": 7, "pipe": 42,
           "dup2": 90, "getpid": 20}
SYS_ARGS = ARG_REGS

ARITH = {"+": "add", "-": "sub", "*": "mul", "&": "and", "|": "orr", "^": "eor"}
SHIFT = {"<<": "lslv", ">>": "asrv"}
CMPCC = {"<": "lt", "<=": "le", ">": "gt", ">=": "ge",
         "==": "eq", "!=": "ne"}


def align16(n: int) -> int:
    return (n + 15) & ~15


def fn_sym(name: str) -> str:
    """A zincar function name → an assembly symbol.

    The source name cannot be used directly: clang's AArch64 assembler treats names like `b2` as reserved
    tokens (`bl b2` reports "expected label or encodable integer pc offset"). A uniform prefix is an
    injection: it dodges the registers and the mnemonics, and it keeps `foo` from colliding with `cfn_foo`.
    """
    return "cfn_" + name


def lbl_sym(f, label: str) -> str:
    return f"cfn_{f.name}_{label}"


def vals_of(ins) -> list:
    if isinstance(ins, Copy):
        return [ins.src]
    if isinstance(ins, Binop):
        return [ins.a, ins.b]
    if isinstance(ins, Load):
        return [ins.base]
    if isinstance(ins, Store):
        return [ins.base, ins.src]
    if isinstance(ins, Branch):
        return [ins.cond]
    if isinstance(ins, Call):
        return list(ins.args)
    if isinstance(ins, Syscall):
        return list(ins.args)
    if isinstance(ins, Ret):
        return [ins.value] if ins.value is not None else []
    return []


def collect_allocas(f) -> dict:
    """Pin the allocas to fixed intervals on the stack: instruction index → (address offset, size).

    The same convention as in the x86_64 backend: the same alloca executed repeatedly in a loop gets the same address.
    """
    plan = {}
    cursor = 0
    for i, ins in enumerate(f.body):
        if isinstance(ins, Alloca):
            size = align16(max(ins.size, 1))
            cursor += size
            plan[i] = (cursor, ins.size)
    return plan


def collect_slots(f) -> list:
    keys = []
    seen = set()

    def add(k):
        if k not in seen:
            seen.add(k)
            keys.append(k)

    for i in range(f.params):
        add(("p", i))

    for ins in f.body:
        dst = getattr(ins, "dst", None)
        if isinstance(dst, int):
            add(("t", dst))
        for v in vals_of(ins):
            if v.kind == "tmp":
                add(("t", v.n))

    return keys


class Emitter:
    def __init__(self, mod: Module, target: str = "macos-aarch64"):
        if target not in TARGETS:
            raise BackendError(f"unknown target {target!r} (available: {' / '.join(TARGETS)})")
        self.mod = mod
        self.target = target
        self.lines: list[str] = []

    # --- output primitives ---

    def op(self, s: str) -> None:
        self.lines.append("    " + s)

    def lbl(self, s: str) -> None:
        self.lines.append(s)

    def blank(self) -> None:
        self.lines.append("")

    # --- immediates / stack slots ---

    def mov_imm(self, reg: str, value: int) -> None:
        """An arbitrary 64-bit immediate → movz/movk."""
        v = value & 0xFFFFFFFFFFFFFFFF
        if 0 <= value <= 0xFFFF:
            self.op(f"mov {reg}, #{value}")
            return
        if -0x10000 <= value < 0:
            self.op(f"mov {reg}, #{value}")
            return
        self.op(f"movz {reg}, #0x{v & 0xFFFF:x}")
        for shift in (16, 32, 48):
            part = (v >> shift) & 0xFFFF
            if part:
                self.op(f"movk {reg}, #0x{part:x}, lsl #{shift}")

    def addr_slot(self, reg: str, off: int) -> None:
        """reg = x29 - off. off may exceed the ±256 of AArch64 ldr/str."""
        if off == 0:
            self.op(f"mov {reg}, x29")
        elif off <= 4095:
            self.op(f"sub {reg}, x29, #{off}")
        else:
            self.mov_imm("x10", off)
            self.op(f"sub {reg}, x29, x10")

    def sub_sp(self, amount: int) -> None:
        if amount == 0:
            return
        if amount <= 4095:
            self.op(f"sub sp, sp, #{amount}")
        else:
            self.mov_imm("x9", amount)
            self.op("sub sp, sp, x9")

    def add_sp(self, amount: int) -> None:
        if amount == 0:
            return
        if amount <= 4095:
            self.op(f"add sp, sp, #{amount}")
        else:
            self.mov_imm("x9", amount)
            self.op("add sp, sp, x9")

    @staticmethod
    def slot(off: dict, v) -> int:
        key = ("t", v.n) if v.kind == "tmp" else ("p", v.n)
        return off[key]

    def load_val(self, reg: str, v, off: dict) -> None:
        if v.kind == "imm":
            self.mov_imm(reg, v.n)
        else:
            self.addr_slot("x9", self.slot(off, v))
            self.op(f"ldr {reg}, [x9]")

    def save_val(self, dst: int, reg: str, off: dict) -> None:
        self.addr_slot("x9", off[("t", dst)])
        self.op(f"str {reg}, [x9]")

    # --- functions ---

    def emit_func(self, f) -> None:
        keys = collect_slots(f)
        off = {k: 8 * (i + 1) for i, k in enumerate(keys)}
        slots = 8 * len(keys)
        allocas = collect_allocas(f)
        extra = max((c for c, _ in allocas.values()), default=0)
        frame = align16(slots + extra)

        self.lbl(f"{fn_sym(f.name)}:")
        self.op("stp x29, x30, [sp, #-16]!")
        self.op("mov x29, sp")
        self.sub_sp(frame)

        for i in range(f.params):
            if i < NREG_ARGS:
                self.addr_slot("x9", off[("p", i)])
                self.op(f"str {ARG_REGS[i]}, [x9]")
            else:
                # The 9th and beyond are on the caller's stack: x29+0 is the saved fp/lr, x29+16 is the
                # first stack argument.
                self.op(f"ldr x0, [x29, #{16 + 8 * (i - NREG_ARGS)}]")
                self.addr_slot("x9", off[("p", i)])
                self.op("str x0, [x9]")

        for idx, ins in enumerate(f.body):
            self.emit_inst(f, ins, off, idx, slots, allocas)

        if not f.body or not isinstance(f.body[-1], Ret):
            self.op("mov x0, #0")
            self.op("mov sp, x29")
            self.op("ldp x29, x30, [sp], #16")
            self.op("ret")
        self.blank()

    def emit_inst(self, f, ins, off: dict, idx: int = -1,
                  slots: int = 0, allocas: dict | None = None) -> None:
        if isinstance(ins, Label):
            self.lbl(f"{lbl_sym(f, ins.name)}:")
            return

        if isinstance(ins, Const):
            self.mov_imm("x0", ins.value)
            self.save_val(ins.dst, "x0", off)
            return

        if isinstance(ins, Copy):
            self.load_val("x0", ins.src, off)
            self.save_val(ins.dst, "x0", off)
            return

        if isinstance(ins, Binop):
            self.load_val("x0", ins.a, off)
            self.load_val("x1", ins.b, off)
            self.emit_binop(ins.op)
            self.save_val(ins.dst, "x0", off)
            return

        if isinstance(ins, Load):
            self.load_val("x0", ins.base, off)
            if ins.offset:
                self.mov_imm("x9", ins.offset)
                self.op("add x0, x0, x9")
            if ins.width == 8:
                self.op("ldr x0, [x0]")
            else:
                self.op("ldrb w0, [x0]")
            self.save_val(ins.dst, "x0", off)
            return

        if isinstance(ins, Store):
            self.load_val("x0", ins.base, off)
            self.load_val("x1", ins.src, off)
            if ins.offset:
                self.mov_imm("x9", ins.offset)
                self.op("add x0, x0, x9")
            if ins.width == 8:
                self.op("str x1, [x0]")
            else:
                self.op("strb w1, [x0]")
            return

        if isinstance(ins, Alloca):
            cursor, _size = allocas[idx]
            self.addr_slot("x0", slots + cursor)
            self.save_val(ins.dst, "x0", off)
            return

        if isinstance(ins, Global):
            self.op(f"adrp x0, {ins.name}@PAGE")
            self.op(f"add x0, x0, {ins.name}@PAGEOFF")
            self.save_val(ins.dst, "x0", off)
            return

        if isinstance(ins, Syscall):
            if ins.name not in SYS_NUM:
                raise BackendError(
                    f"{f.name}: unknown system call {ins.name!r} (IR validation did not catch it; internal error)")
            if len(ins.args) > len(SYS_ARGS):
                raise BackendError(
                    f"{f.name}: syscall {ins.name} has too many arguments (the kernel reads only {len(SYS_ARGS)} registers)")
            for i, a in enumerate(ins.args):
                self.load_val(SYS_ARGS[i], a, off)
            if ins.name == "open" and len(ins.args) < 3:
                self.op("mov x2, #0")
            self.op(f"mov x16, #{SYS_NUM[ins.name]}")
            self.op("svc #0x80")
            if ins.name != "exit":
                # Darwin arm64: on failure C=1 and x0 = a positive errno. cneg turns it negative.
                self.op("cneg x0, x0, cs")
            if ins.dst is not None:
                self.save_val(ins.dst, "x0", off)
            return

        if isinstance(ins, Jump):
            self.op(f"b {lbl_sym(f, ins.target)}")
            return

        if isinstance(ins, Branch):
            self.load_val("x0", ins.cond, off)
            self.op(f"cbnz x0, {lbl_sym(f, ins.then_)}")
            self.op(f"b {lbl_sym(f, ins.else_)}")
            return

        if isinstance(ins, Call):
            nstack = len(ins.args) - NREG_ARGS
            pad = align16(8 * nstack) if nstack > 0 else 0
            if pad:
                self.sub_sp(pad)
                for i in range(nstack):
                    self.load_val("x0", ins.args[NREG_ARGS + i], off)
                    self.op(f"str x0, [sp, #{8 * i}]")
            for i in range(min(len(ins.args), NREG_ARGS)):
                self.load_val(ARG_REGS[i], ins.args[i], off)
            self.op(f"bl {fn_sym(ins.fn)}")
            if pad:
                self.add_sp(pad)
            if ins.dst is not None:
                self.save_val(ins.dst, "x0", off)
            return

        if isinstance(ins, Ret):
            if ins.value is not None:
                self.load_val("x0", ins.value, off)
            else:
                self.op("mov x0, #0")
            self.op("mov sp, x29")
            self.op("ldp x29, x30, [sp], #16")
            self.op("ret")
            return

        raise BackendError(f"Unknown instruction: {type(ins).__name__}")

    def emit_binop(self, op: str) -> None:
        if op in ARITH:
            self.op(f"{ARITH[op]} x0, x0, x1")
            return
        if op in SHIFT:
            self.op(f"{SHIFT[op]} x0, x0, x1")
            return
        if op == "/":
            self.op("sdiv x0, x0, x1")
            return
        if op == "%":
            self.op("sdiv x2, x0, x1")
            self.op("msub x0, x2, x1, x0")
            return
        if op in CMPCC:
            self.op("cmp x0, x1")
            self.op(f"cset x0, {CMPCC[op]}")
            return
        raise BackendError(f"Unsupported operator: {op!r}")

    # --- module ---

    def emit_module(self) -> str:
        if "main" not in self.mod.funcs:
            raise BackendError("No main function; cannot link into an executable file")

        main = self.mod.funcs["main"]
        stack = STACK_BYTES

        self.lbl(".text")
        self.lbl(".globl _start")
        self.lbl("_start:")
        # The entry of dyld/LC_MAIN does not put argc/argv on the stack: x0 = argc, x1 = argv. What
        # zcr_argc/zcr_argv want is [sp]=argc and [sp+8+i*8]=argv[i], so pass argv-8. x19 is callee-saved
        # and safe across the mmap.
        self.op("sub x19, x1, #8")

        # Open the stack ourselves: mmap(NULL, STACK_BYTES, RW, PRIVATE|ANON, -1, 0)
        self.op("mov x0, #0")
        self.mov_imm("x1", stack)
        self.op("mov x2, #3")
        self.mov_imm("x3", 0x1002)
        self.op("mov x4, #-1")
        self.op("mov x5, #0")
        self.op("mov x16, #197")
        self.op("svc #0x80")
        self.op("cneg x0, x0, cs")
        self.mov_imm("x9", stack)
        self.op("add x0, x0, x9")
        # Keep 16 bytes: arm64 only requires 16-byte alignment; native execution does not go through Rosetta.
        self.op("sub sp, x0, #16")

        if main.params >= 1:
            # A legacy of v0.1: the first argument is a 64 KiB block of writable memory.
            self.op("mov x0, #0")
            self.mov_imm("x1", 65536)
            self.op("mov x2, #3")
            self.mov_imm("x3", 0x1002)
            self.op("mov x4, #-1")
            self.op("mov x5, #0")
            self.op("mov x16, #197")
            self.op("svc #0x80")
            self.op("cneg x0, x0, cs")
            self.op("mov x9, x0")
            for i in range(1, min(main.params, NREG_ARGS)):
                self.op(f"mov {ARG_REGS[i]}, #0")
            self.op("mov x0, x9")

        if main.params >= 2:
            self.op("mov x1, x19")
            for i in range(2, min(main.params, NREG_ARGS)):
                self.op(f"mov {ARG_REGS[i]}, #0")

        nstack = main.params - NREG_ARGS
        pad = align16(8 * nstack) if nstack > 0 else 0
        if pad:
            self.sub_sp(pad)
            for i in range(nstack):
                self.op(f"str xzr, [sp, #{8 * i}]")

        self.op("bl " + fn_sym("main"))
        if pad:
            self.add_sp(pad)
        self.op("mov x16, #1")   # SYS_exit
        self.op("svc #0x80")
        self.blank()

        for f in self.mod.funcs.values():
            self.emit_func(f)

        if self.mod.data:
            self.lbl(".data")
            for sym, blob in self.mod.data.items():
                self.lbl(".p2align 3")
                self.lbl(f"{sym}:")
                self.op(f'.ascii "{escape(blob)}"')

        return "\n".join(self.lines).rstrip("\n") + "\n"


def compile_module(mod: Module, target: str = "macos-aarch64") -> str:
    return Emitter(mod, target).emit_module()


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: aarch64.py <file.ir> [-o out.s]", file=sys.stderr)
        return 2
    out_path = None
    args = []
    i = 1
    while i < len(argv):
        if argv[i] == "-o" and i + 1 < len(argv):
            out_path = argv[i + 1]
            i += 2
        else:
            args.append(argv[i])
            i += 1
    if not args:
        print("Usage: aarch64.py <file.ir> [-o out.s]", file=sys.stderr)
        return 2
    src_path = Path(args[0])
    try:
        from ir.model import parse
        mod = parse(src_path.read_text(encoding="utf-8"))
    except OSError as e:
        print(f"Cannot read {src_path}: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"{src_path}: {e}", file=sys.stderr)
        return 1
    try:
        text = compile_module(mod)
    except BackendError as e:
        print(f"backend error: {e}", file=sys.stderr)
        return 1
    if out_path:
        Path(out_path).write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
