"""IR → x86-64 assembly text (handed to asm0/zincaras to be encoded into an ELF).

This is the "naive backend": every parameter and every temporary occupies one 8-byte stack slot, and every
IR instruction goes through "read the stack → compute → write the stack". There is no register allocation.

Why start here:

- **Correctness first**. The values all live on the stack, so no function call can corrupt them and
  "a register got clobbered around the call" cannot occur at the root.
- **Register allocation is a pure optimisation**. When S8 replaces the whole backend, not a line of the
  frontend or the IR changes — the second implementation of the "two-implementations rule" in ARCHITECTURE.md M2.

The cost is stated in plain numbers: hot loops are about 3–10 times slower. But it lives only in this layer
and does not leak into the frontend nor pollute the shape of the IR.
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


ARG_REGS = ["rdi", "rsi", "rdx", "rcx", "r8", "r9"]

# The 7th argument and beyond go on the stack (x86-64 SysV). These numbers are a hard fact of the ABI, not a
# capability limit of this backend: the first 6 integer arguments go in registers, the 7th and beyond sit above
# the return address, reclaimed by the **caller** — the kernel's syscall reads only 6 registers, not the stack.
NREG_ARGS = len(ARG_REGS)

# The fourth syscall argument is r10, not rcx — rcx is used by the syscall instruction itself to hold the
# return address. The single easiest character to get wrong on x86-64: nothing complains, the args shift.
SYS_NUM = {"read": 0, "write": 1, "open": 2, "close": 3, "exit": 60,
           "fork": 57, "execve": 59, "wait4": 61, "pipe": 22, "dup2": 33,
           "getpid": 39}
SYS_ARGS = ["rdi", "rsi", "rdx", "r10", "r8", "r9"]

# `mmap` is only for `_start` (to open the stack) and is not in the language whitelist — the user cannot
# write it. Both tables need it, otherwise _start has no number to look up.
SYS_NUM["mmap"] = 9

# The macOS numbers are a BSD-class prefix plus the number: 0x2000000 | n. The five names exist on both
# targets, so this table is given twice per target instead of making the prefix an expression — the prefix
# is a platform fact, and mixing it into arithmetic makes people think it can be derived.
SYS_NUM_MACOS = {"read": 0x2000003, "write": 0x2000004, "open": 0x2000005,
                 "close": 0x2000006, "exit": 0x2000001, "mmap": 0x20000C5,
                 "fork": 0x2000002, "execve": 0x200003B, "wait4": 0x2000007,
                 "pipe": 0x200002A, "dup2": 0x200005A, "getpid": 0x2000014}

#: The supported targets. The default is linux-x86_64, and the product is byte-identical to before it was written.
TARGETS = ("linux-x86_64", "macos-x86_64")

ARITH = {"+": "add", "-": "sub", "*": "imul", "&": "and", "|": "or", "^": "xor"}
SHIFT = {"<<": "shl", ">>": "sar"}
CMPCC = {"<": "setl", "<=": "setle", ">": "setg", ">=": "setge",
         "==": "sete", "!=": "setne"}


def align16(n: int) -> int:
    return (n + 15) & ~15


def vals_of(ins) -> list:
    """All the Vals that occur in one instruction (used to allocate stack slots)."""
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
    """Pin every alloca to a stack interval: instruction index → (address offset, size).

    An honest statement of the limits of this implementation: **the same alloca executed repeatedly in a loop
    yields the same address**. Real dynamic allocation has to move rsp at run time, and that would make every
    `[rbp-x]` addressing unreliable — the area under the frame pointer may be overwritten at any moment. The
    way zincar uses it is "allocate a buffer on entry to the function", so a fixed slot is enough, and it
    also keeps rsp constant throughout the body: the 16-byte call alignment no longer needs attention.

    A project that really needs a dynamic stack will replace this backend layer; the frontend and IR never see it.
    """
    plan = {}
    cursor = 0
    for i, ins in enumerate(f.body):
        if isinstance(ins, Alloca):
            size = align16(max(ins.size, 1))
            cursor += size
            plan[i] = (cursor, ins.size)      # the address = rbp - cursor
    return plan


def collect_slots(f) -> list:
    """Allocate the slots in order of first appearance, so the output is deterministic.

    The parameters come first (p0 at rbp-8), then the temporaries. The order is the numbering; nothing is
    sorted — sorting introduces a comparison rule, and a comparison rule is another convention to maintain.
    """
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
    def __init__(self, mod: Module, target: str = "linux-x86_64"):
        self.mod = mod
        self.target = target
        self.lines: list[str] = []

    # --- platform facts ---

    @property
    def is_macos(self) -> bool:
        return self.target == "macos-x86_64"

    def sys_num(self, name: str) -> int:
        """The syscall number.

        The target dependence lands here and nowhere else: all the emitting code downstream asks this function
        instead of judging the target itself — scattered judgements inevitably miss one spot, and the missed
        spot shows up as "a Linux number sneaks into the mac product", blowing up only at run time.

        `mmap` is not in the language whitelist (the user cannot write it), but `_start` needs it to open
        the stack, so it has to be known here — the whitelist constrains the language, not the compiler itself.
        """
        table = SYS_NUM_MACOS if self.is_macos else SYS_NUM
        if name not in table:
            raise BackendError(f"Unknown syscall {name!r} (IR validation did not catch it, this is an internal error)")
        return table[name]

    @property
    def mmap_flags(self) -> str:
        """MAP_PRIVATE | MAP_ANON*, written as a literal in the assembly text.

        The flags for an anonymous mapping are **completely different** on the two platforms, not "roughly the same":

            Linux   MAP_PRIVATE 0x02 | MAP_ANONYMOUS 0x20 = 0x22
            macOS   MAP_PRIVATE 0x02 | MAP_ANON      0x1000 = 0x1002

        Copying Linux's 0x22 to macOS is wrong: 0x20 is MAP_RESERVED0080 there (a historical flag never
        implemented), so the anonymous mapping does not hold — mmap fails, and after normalisation the
        failure shows up as a negative rax, which `add rax, STACK_BYTES` then uses as an address, jumping
        into unmapped memory.

        A **string** is returned rather than an integer: the assembler eats literals, and `0x22` and `34`
        are numerically equal but textually different — the default product must stay byte-identical
        (tests/target.sh pins this down), so Python's decimal formatting must not sneak in here.
        """
        return "0x1002" if self.is_macos else "0x22"

    # --- output primitives ---

    def op(self, s: str) -> None:
        self.lines.append("    " + s)

    def lbl(self, s: str) -> None:
        self.lines.append(s)

    def blank(self) -> None:
        self.lines.append("")

    # --- reading and writing values ---

    @staticmethod
    def slot(off: dict, v) -> str:
        key = ("t", v.n) if v.kind == "tmp" else ("p", v.n)
        return f"[rbp-{off[key]}]"

    def load_val(self, reg: str, v, off: dict) -> None:
        if v.kind == "imm":
            self.op(f"mov {reg}, {v.n}")
        else:
            self.op(f"mov {reg}, {self.slot(off, v)}")

    def save_val(self, dst: int, reg: str, off: dict) -> None:
        self.op(f"mov [rbp-{off[('t', dst)]}], {reg}")

    # --- functions ---

    def normalize_syscall_error(self) -> None:
        """Translate the macOS error convention into the language level "failure is negative".

        The error conventions of the two platforms are entirely different:

            Linux   on failure rax = -4095..-1 (a negative errno), CF is meaningless
            macOS   on failure rax = a positive errno, CF = 1

        The spec §3.11 says "failure is negative", and zcr_readfile in `rt/zcr.zcr` detects the error with
        `fd < 0` / `n < 0`. Without the normalisation a failed open on macOS returns +2 (ENOENT), which is
        taken for fd=2 and read on — not an error but a **silently wrong result**.

        The trick is to multiply rax by (1 - 2*CF): on success it is multiplied by 1 and returned unchanged,
        on failure by -1, giving -errno. The verdict rests on CF and not on the value of errno, so even if
        macOS one day makes errno 64-bit the semantics do not change; guessing from the magnitude of errno
        breaks when errno happens to equal a legitimate return value.

        These five instructions are **measured**, not derived — the same .cas was run on a real CPU along
        both the success and the failure path (failure rax=2 → 254, success rax=5 → 5). I got the derivation
        wrong twice:

          - `and rax, rcx` (mask -1) **keeps** the positive errno — a bitwise and is not a negation
          - `setb al` clobbers the low 8 bits of rax — rax is the return value, so the 8-bit register must
            be chosen differently (cl is not in SYS_ARGS)
        """
        self.op("setb cl")           # CF → cl (not al: rax is the return value)
        self.op("movzx rcx, cl")     # rcx = 0 or 1
        self.op("add rcx, rcx")      # rcx = 0 or 2
        self.op("sub rcx, 1")        # rcx = -1 or 1
        self.op("neg rcx")           # rcx = 1 or -1 (times 1 on success, times -1 on failure)
        self.op("imul rax, rcx")     # rax = the original value or -errno

    def emit_func(self, f) -> None:
        keys = collect_slots(f)
        off = {k: 8 * (i + 1) for i, k in enumerate(keys)}
        slots = 8 * len(keys)
        allocas = collect_allocas(f)
        extra = max((c for c, _ in allocas.values()), default=0)
        frame = align16(slots + extra)

        self.lbl(f"{f.name}:")
        self.op("push rbp")
        self.op("mov rbp, rsp")
        if frame:
            self.op(f"sub rsp, {frame}")

        # Move the arguments into the stack slots. After this move the function body never touches an ABI
        # register again, so problems like "the call clobbered rdi" cannot occur.
        #
        # The first 6 come from registers; the 7th and beyond are already on the caller's stack, at positions
        # fixed by the ABI: rbp+0 is the saved rbp, rbp+8 is the return address, so the 7th argument is at
        # rbp+16, one every 8 bytes after that. A wrong offset does not complain, it just makes the 7th
        # argument read the return address — so it is a constant and takes part in no run-time computation.
        for i in range(f.params):
            if i < NREG_ARGS:
                self.op(f"mov [rbp-{off[('p', i)]}], {ARG_REGS[i]}")
            else:
                self.op(f"mov rax, [rbp+{16 + 8 * (i - NREG_ARGS)}]")
                self.op(f"mov [rbp-{off[('p', i)]}], rax")

        for idx, ins in enumerate(f.body):
            self.emit_inst(f, ins, off, idx, slots, allocas)

        # A function ending in ret is the IR's convention; if there is none, add a fallback so the generated code does not run wild
        if not f.body or not isinstance(f.body[-1], Ret):
            self.op("mov rax, 0")
            self.op("mov rsp, rbp")
            self.op("pop rbp")
            self.op("ret")
        self.blank()

    def emit_inst(self, f, ins, off: dict, idx: int = -1,
                  slots: int = 0, allocas: dict | None = None) -> None:
        if isinstance(ins, Label):
            self.lbl(f"{f.name}_{ins.name}:")
            return

        if isinstance(ins, Const):
            self.op(f"mov rax, {ins.value}")
            self.save_val(ins.dst, "rax", off)
            return

        if isinstance(ins, Copy):
            self.load_val("rax", ins.src, off)
            self.save_val(ins.dst, "rax", off)
            return

        if isinstance(ins, Binop):
            self.load_val("rax", ins.a, off)
            self.load_val("rcx", ins.b, off)
            self.emit_binop(ins.op)
            self.save_val(ins.dst, "rax", off)
            return

        if isinstance(ins, Load):
            self.load_val("rax", ins.base, off)
            if ins.offset:
                self.op(f"lea rax, [rax+{ins.offset}]")
            if ins.width == 8:
                self.op("mov rax, [rax]")
            else:
                self.op("movzx rax, byte [rax]")
            self.save_val(ins.dst, "rax", off)
            return

        if isinstance(ins, Store):
            self.load_val("rax", ins.base, off)
            self.load_val("rcx", ins.src, off)
            if ins.offset:
                self.op(f"lea rax, [rax+{ins.offset}]")
            if ins.width == 8:
                self.op("mov [rax], rcx")
            else:
                self.op("mov [rax], cl")     # 88 /r: writes only the lowest byte
            return

        if isinstance(ins, Alloca):
            cursor, _size = allocas[idx]
            self.op(f"lea rax, [rbp-{slots + cursor}]")
            self.save_val(ins.dst, "rax", off)
            return

        if isinstance(ins, Global):
            self.op(f"mov rax, {ins.name}")
            self.save_val(ins.dst, "rax", off)
            return

        if isinstance(ins, Syscall):
            # The whitelist already stops it at the IR layer (ir/model.py), so getting here means the validation
            # has a hole. Raise an explicit error, not a KeyError: the latter disguises a contract violation as a bug.
            if ins.name not in SYS_NUM:
                raise BackendError(
                    f"{f.name}: unknown system call {ins.name!r} (IR validation did not catch it; internal error)")
            # This one is of a **different nature** from the 6 arguments of a function call and must not be relaxed
            # together: the syscall instruction reads only 6 registers and the kernel never reads the user stack, so
            # passing arguments on the stack does not apply. It is a hard fact of the ABI, not a backend limit.
            if len(ins.args) > len(SYS_ARGS):
                raise BackendError(
                    f"{f.name}: syscall {ins.name} has too many arguments (the kernel reads only {len(SYS_ARGS)} registers)")
            # Read all the arguments into the registers first, then set the number — the number occupies rax
            # too, and the other way round the last argument would clobber it.
            for i, a in enumerate(ins.args):
                self.load_val(SYS_ARGS[i], a, off)
            # The macOS open takes three arguments (one more, the mode), while sys_open has only two: the
            # kernel reads rdx as the mode. The sys_open of zincar never creates a file, so the mode is
            # unused — but the register must not hold garbage, because what garbage does depends on the
            # kernel: it may be ignored, or it may be EACCES.
            if self.is_macos and ins.name == "open" and len(ins.args) < 3:
                self.op("mov rdx, 0")
            self.op(f"mov rax, {self.sys_num(ins.name)}")
            self.op("syscall")
            # exit does not return: normalising it is pointless and would add 6 never-executed instructions
            # after the `syscall` (never executed, but they take bytes and give the two sides one more
            # pointless difference in the differential comparison baseline).
            if self.is_macos and ins.name != "exit":
                self.normalize_syscall_error()
            if ins.dst is not None:
                self.save_val(ins.dst, "rax", off)
            return

        if isinstance(ins, Jump):
            self.op(f"jmp {f.name}_{ins.target}")
            return

        if isinstance(ins, Branch):
            self.load_val("rax", ins.cond, off)
            self.op("test rax, rax")
            self.op(f"jne {f.name}_{ins.then_}")
            self.op(f"jmp {f.name}_{ins.else_}")
            return

        if isinstance(ins, Call):
            nstack = len(ins.args) - NREG_ARGS
            pad = align16(8 * nstack) if nstack > 0 else 0
            if pad:
                # The 7th and beyond go on the stack. **pad must be aligned to 16**: before a call rsp must be
                # 16-aligned (the callee's SSE code uses movaps directly, and getting it wrong is a SIGSEGV rather
                # than a shifted argument). With an odd number of stack arguments 8 extra bytes are padded, at the
                # **higher address**, so the 7th argument is still at [rsp+0] — matching the rbp+16 read by the callee.
                self.op(f"sub rsp, {pad}")
                for i in range(nstack):
                    self.load_val("rax", ins.args[NREG_ARGS + i], off)
                    self.op(f"mov [rsp+{8 * i}], rax")
            # Read everything out of the stack before it goes into the registers: the sources are all rbp-relative
            # addresses and cannot overwrite each other. rax is not in ARG_REGS, so it clobbers no real argument.
            for i in range(min(len(ins.args), NREG_ARGS)):
                self.load_val(ARG_REGS[i], ins.args[i], off)
            self.op(f"call {ins.fn}")
            if pad:
                self.op(f"add rsp, {pad}")     # the caller reclaims it: SysV does not let the callee touch the stack
            if ins.dst is not None:
                self.save_val(ins.dst, "rax", off)
            return

        if isinstance(ins, Ret):
            if ins.value is not None:
                self.load_val("rax", ins.value, off)
            else:
                self.op("mov rax, 0")
            self.op("mov rsp, rbp")
            self.op("pop rbp")
            self.op("ret")
            return

        raise BackendError(f"Unknown instruction: {type(ins).__name__}")

    def emit_binop(self, op: str) -> None:
        if op in ARITH:
            self.op(f"{ARITH[op]} rax, rcx")
            return

        if op in SHIFT:
            self.op(f"{SHIFT[op]} rax, cl")
            return

        if op == "/":
            self.op("cqo")
            self.op("idiv rcx")
            return

        if op == "%":
            self.op("cqo")
            self.op("idiv rcx")
            self.op("mov rax, rdx")
            return

        if op in CMPCC:
            self.op("cmp rax, rcx")
            self.op(f"{CMPCC[op]} al")
            self.op("movzx rax, al")
            return

        raise BackendError(f"Unsupported operator: {op!r}")

    # --- module ---

    def emit_module(self) -> str:
        if "main" not in self.mod.funcs:
            raise BackendError("No main function; cannot link into an executable file")

        main = self.mod.funcs["main"]

        self.lbl("_start:")
        # The entry stack pointer must be stashed in a callee-saved register at once: it points at
        # [argc][argv0][argv1]..., the only place the whole program can see the command line.
        # The mmap syscall goes through in between and clobbers rsi/rdi, so only r12 is safe.
        self.op("mov r12, rsp")
        # We open our own stack: the kernel default stack limit is 8 MB (RLIMIT_STACK), while
        # the self-hosted zincarc must hold the source, the expanded text, the tokens, the AST, the IR
        # and the assembly -- six buffers, measured at about 12 MB. Rather than make every user
        # remember `ulimit -s`, switch to a stack we mmap ourselves at entry -- which is what
        # self-hosting compilers commonly do (neither Go nor Rust relies on the kernel default stack).
        #
        # The size comes from STACK_BYTES in limits.zcr (= AST_MAX x per-frame bound): tree traversal
        # is post-order recursion, so the stack must first carry the full depth before any guardrail
        # can speak. limits.py reads the same limits.zcr for the value rather than hardcoding an
        # integer here -- if each of the two backends wrote its own, a capacity change would land on
        # only one side (tests/target.sh pins that).
        # An anonymous mapping is paged in on demand, so the real RSS only counts the pages touched.
        # The old stack pointer stays in r12 and argv remains readable (that mapping was never unmapped).
        stack = STACK_BYTES
        self.op(f"mov eax, {self.sys_num('mmap')}")
        self.op("xor edi, edi")      # addr = NULL
        self.op(f"mov esi, {stack}")  # len  = STACK_BYTES
        self.op("mov edx, 3")        # PROT_READ | PROT_WRITE
        self.op(f"mov r10d, {self.mmap_flags}")    # MAP_PRIVATE | MAP_ANON*
        self.op("mov r8, -1")        # fd
        self.op("xor r9d, r9d")      # offset
        self.op("syscall")
        if self.is_macos:
            self.normalize_syscall_error()
        self.op(f"add rax, {stack}")   # the assembler's [base+disp] takes only a literal
        # macOS leaves 4 KiB, not just the 16-byte ABI alignment slack: Rosetta uses a little space
        # above rsp on the syscall return path, and with only 16 bytes reserved the process SIGSEGVs
        # at exit (the stack top lands exactly at the end of the mmap). Linux keeps 16, product unchanged.
        if self.is_macos:
            self.op("lea rsp, [rax-4096]")
        else:
            self.op("lea rsp, [rax-16]")
        # main's first argument is by convention the address of a writable memory block.
        # This is a v0.1 legacy: the IR had no Alloca back then, so load/store could only work off
        # memory handed in from outside. After v0.2 new code should use alloc; this channel is kept
        # only so the old mem.ir still runs -- it is also the ready-made start of "give the program a heap".
        # a ready-made start.
        #
        # The second argument is the entry stack pointer (argv). Without it the compiler could only
        # read the source by hardcoding the file name -- exactly where a "tool" degrades into an "example".
        if main.params >= 1:
            self.op(f"mov eax, {self.sys_num('mmap')}")
            self.op("xor edi, edi")      # addr = NULL
            self.op("mov esi, 65536")    # len  = 64 KiB
            self.op("mov edx, 3")        # PROT_READ | PROT_WRITE
            self.op(f"mov r10d, {self.mmap_flags}")    # MAP_PRIVATE | MAP_ANON*
            self.op("mov r8, -1")        # fd
            self.op("xor r9d, r9d")      # offset
            self.op("syscall")
            if self.is_macos:
                self.normalize_syscall_error()
            self.op("mov rdi, rax")
            for i in range(1, min(main.params, NREG_ARGS)):
                self.op(f"mov {ARG_REGS[i]}, 0")
        if main.params >= 2:
            self.op("mov rsi, r12")
            for i in range(2, min(main.params, NREG_ARGS)):
                self.op(f"mov {ARG_REGS[i]}, 0")
        # main's 7th argument and beyond: no caller lays them out for us, so we pad a block of zeros.
        # The pad size is aligned to 16, so the alignment before the call is not broken.
        nstack = main.params - NREG_ARGS
        pad = align16(8 * nstack) if nstack > 0 else 0
        if pad:
            self.op(f"sub rsp, {pad}")
            for i in range(nstack):
                self.op("mov rax, 0")
                self.op(f"mov [rsp+{8 * i}], rax")
        self.op("call main")
        if pad:
            self.op(f"add rsp, {pad}")
        self.op("mov rdi, rax")
        self.op(f"mov eax, {self.sys_num('exit')}")      # SYS_exit
        self.op("syscall")                                # does not return, no need to normalize
        self.blank()

        for f in self.mod.funcs.values():
            self.emit_func(f)

        # The static data section. Placing it after .text is an asm0 convention (single PT_LOAD, R+X) --
        # that is, the data page is executable; this is the debt S2 left behind, to be repaid when
        # S6 writes a real section table. It does not affect correctness today, only exploitability.
        if self.mod.data:
            self.lbl(".data")
            for sym, blob in self.mod.data.items():
                self.lbl(f"{sym}:")
                self.op(f'.ascii "{escape(blob)}"')

        return "\n".join(self.lines).rstrip("\n") + "\n"


def compile_module(mod: Module, target: str = "linux-x86_64") -> str:
    if target not in TARGETS:
        raise BackendError(f"unknown target {target!r} (available: {' / '.join(TARGETS)})")
    return Emitter(mod, target).emit_module()


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: x86_64.py <file.ir> [-o out.cas]", file=sys.stderr)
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
        print("Usage: x86_64.py <file.ir> [-o out.cas]", file=sys.stderr)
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
