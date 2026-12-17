"""Opt-in Linux AArch64 target for the Python reference driver.

Reuse the frozen emitter's integer AAPCS64 function lowering, not its Darwin
process entry or kernel interface. This does not extend the frozen seed chain.
"""

from cc.back.aarch64 import ARG_REGS, NREG_ARGS, BackendError, Emitter, align16, fn_sym
from ir.model import Global, Syscall, escape
from limits.limits import STACK_BYTES

TARGET = "linux-aarch64"

# Linux AArch64 uses the asm-generic syscall table. The values below are for
# this target, independent of the platform on which the Python driver runs.
SYS_NUM = {"read": 63, "write": 64, "close": 57, "exit": 93, "open": 56}
SYS_ARITY = {"read": 3, "write": 3, "close": 1, "exit": 1, "open": 2}


class LinuxEmitter(Emitter):
    def __init__(self, mod):
        self.mod = mod
        self.target = TARGET
        self.lines = []

    def syscall(self, number):
        self.op(f"mov x8, #{number}")
        self.op("svc #0")  # x0 already contains a Linux negative errno on failure.

    def emit_inst(self, f, ins, off, idx=-1, slots=0, allocas=None):
        if isinstance(ins, Global):
            self.op(f"adrp x0, {ins.name}")
            self.op(f"add x0, x0, :lo12:{ins.name}")
            self.save_val(ins.dst, "x0", off)
            return
        if not isinstance(ins, Syscall):
            return super().emit_inst(f, ins, off, idx, slots, allocas)

        name = ins.name
        if name not in SYS_NUM:
            raise BackendError(f"{f.name}: syscall {name!r} is not supported by {TARGET}")
        if len(ins.args) != SYS_ARITY[name]:
            raise BackendError(f"{f.name}: wrong number of arguments to syscall {name!r}")
        for i, arg in enumerate(ins.args):
            self.load_val(ARG_REGS[i], arg, off)
        if name == "open":
            # AArch64 Linux has openat, not open. The frozen frontend
            # accepts non-creating sys_open(path, flags), so mode is unused.
            self.op("mov x3, #0")
            self.op("mov x2, x1")
            self.op("mov x1, x0")
            self.op("mov x0, #-100")  # AT_FDCWD
        self.syscall(SYS_NUM[name])
        if ins.dst is not None:
            self.save_val(ins.dst, "x0", off)

    def mmap(self, size):
        self.op("mov x0, #0")
        self.mov_imm("x1", size)
        self.op("mov x2, #3")  # PROT_READ | PROT_WRITE
        self.op("mov x3, #34")  # MAP_PRIVATE | MAP_ANONYMOUS
        self.op("mov x4, #-1")
        self.op("mov x5, #0")
        self.syscall(222)
        self.op("cmp x0, xzr")
        self.op("cset x9, lt")
        self.op("cbnz x9, .L_linux_start_failed")

    def emit_module(self):
        main = self.mod.funcs.get("main")
        if main is None:
            raise BackendError("No main function; cannot link into an executable file")

        self.lbl(".text")
        self.lbl(".globl _start")
        self.lbl("_start:")
        # Linux places argc, argv and envp on the initial stack. Preserve
        # that pointer before switching to the reference backend's stack.
        self.op("mov x19, sp")
        self.mmap(STACK_BYTES)
        self.mov_imm("x9", STACK_BYTES)
        self.op("add x0, x0, x9")
        self.op("sub sp, x0, #16")

        if main.params >= 1:
            self.mmap(65536)  # Legacy main parameter: zero-filled heap.
        if main.params >= 2:
            self.op("mov x1, x19")
        for reg in ARG_REGS[2:min(main.params, NREG_ARGS)]:
            self.op(f"mov {reg}, #0")
        nstack = max(main.params - NREG_ARGS, 0)
        self.sub_sp(align16(8 * nstack))
        for i in range(nstack):
            self.op(f"str xzr, [sp, #{8 * i}]")
        self.op("bl " + fn_sym("main"))
        self.syscall(SYS_NUM["exit"])
        self.lbl(".L_linux_start_failed:")
        self.op("mov x0, #125")
        self.syscall(SYS_NUM["exit"])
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


def compile_module(mod):
    return LinuxEmitter(mod).emit_module()
