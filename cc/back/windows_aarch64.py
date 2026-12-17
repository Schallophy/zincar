"""Python seed IR lowering for Windows ARM64 (native PE, not ARM64EC)."""

from pathlib import Path

from cc.back.aarch64 import (
    ARG_REGS, Emitter, BackendError, align16, collect_allocas, collect_slots, fn_sym,
)
from ir.model import Call, Global, Ret, Syscall

TARGET = "windows-aarch64"
SYSCALLS = {"exit", "read", "write", "open", "close"}


class WindowsEmitter(Emitter):
    def __init__(self, mod):
        super().__init__(mod)
        self.target = TARGET

    def alloc_frame(self, frame):
        if frame == 0:
            return
        if frame <= 4080:
            self.op(f"sub sp, sp, #{frame}")
        else:
            # MS ABI: x15 holds the allocation in 16-byte units. The helper
            # probes every intervening page without moving sp or changing x0-x8.
            start = len(self.lines)
            self.mov_imm("x15", frame // 16)
            self.op("bl zcr_stack_probe")
            count = len(self.lines) - start
            for at in range(count):
                self.lines.insert(start + 2 * at + 1, "    .seh_nop")
            self.op("sub sp, sp, x15, lsl #4")
        self.op(f".seh_stackalloc {frame}")

    def emit_func(self, f):
        keys = collect_slots(f)
        off = {k: 8 * (i + 1) for i, k in enumerate(keys)}
        slots = 8 * len(keys)
        allocas = collect_allocas(f)
        extra = max((c for c, _ in allocas.values()), default=0)
        # Windows does not use x64 shadow space. All stack arguments are in the
        # bottom of our fixed frame; sp does not move between prolog and epilog.
        outgoing = max((len(i.args) - 8 for i in f.body if isinstance(i, Call)), default=0)
        frame = align16(slots + extra + 8 * max(0, outgoing))
        if frame > 0xfffffff0:
            raise BackendError(f"{f.name}: frame exceeds the Windows ARM64 unwind format")

        name = fn_sym(f.name)
        self.lbl(f".seh_proc {name}")
        self.lbl(f"{name}:")
        self.op("stp x29, x30, [sp, #-16]!")
        self.op(".seh_save_fplr_x 16")
        self.op("mov x29, sp")
        self.op(".seh_set_fp")
        self.alloc_frame(frame)
        self.op(".seh_endprologue")
        for i in range(f.params):
            self.addr_slot("x9", off[("p", i)])
            if i < 8:
                self.op(f"str x{i}, [x9]")
            else:
                self.op(f"ldr x0, [x29, #{16 + 8 * (i - 8)}]")
                self.op("str x0, [x9]")

        for idx, ins in enumerate(f.body):
            self.emit_inst(f, ins, off, idx, slots, allocas)
        if not f.body or not isinstance(f.body[-1], Ret):
            self.op("mov x0, #0")
        self.lbl(f".Lzcr_ret_{name}:")
        self.op(".seh_startepilogue")
        self.op("mov sp, x29")
        self.op(".seh_set_fp")
        self.op("ldp x29, x30, [sp], #16")
        self.op(".seh_save_fplr_x 16")
        self.op("ret")
        self.op(".seh_nop")

        self.op(".seh_endepilogue")
        self.lbl(".seh_endproc")
        self.blank()

    def emit_inst(self, f, ins, off, idx=-1, slots=0, allocas=None):
        if isinstance(ins, Ret):
            if ins.value is None:
                self.op("mov x0, #0")
            else:
                self.load_val("x0", ins.value, off)
            self.op(f"b .Lzcr_ret_{fn_sym(f.name)}")
        elif isinstance(ins, Call):
            for i, v in enumerate(ins.args[8:]):
                self.load_val("x0", v, off)
                self.op(f"str x0, [sp, #{8 * i}]")
            for reg, v in zip(ARG_REGS, ins.args):
                self.load_val(reg, v, off)
            self.op(f"bl {fn_sym(ins.fn)}")
            if ins.dst is not None:
                self.save_val(ins.dst, "x0", off)
        elif isinstance(ins, Global):
            self.op(f"adrp x0, {ins.name}")
            self.op(f"add x0, x0, :lo12:{ins.name}")
            self.save_val(ins.dst, "x0", off)
        elif isinstance(ins, Syscall):
            if ins.name not in SYSCALLS:
                raise BackendError(f"{f.name}: syscall {ins.name!r} not supported on {TARGET}")
            for reg, v in zip(ARG_REGS, ins.args):
                self.load_val(reg, v, off)
            self.op(f"bl zcr_windows_{ins.name}")
            if ins.dst is not None:
                self.save_val(ins.dst, "x0", off)
        else:
            super().emit_inst(f, ins, off, idx, slots, allocas)

    def emit_module(self):
        main = self.mod.funcs.get("main")
        if main is None:
            raise BackendError("No main function; cannot link into an executable file")
        if main.params > 2:
            raise BackendError(f"{TARGET}: entry point supports main with 0, 1 or 2 parameters")
        self.lbl(f".equ ZCR_MAIN_PARAMS, {main.params}")
        self.lbl(".text")
        self.lbl(".globl cfn_main")
        for f in self.mod.funcs.values():
            self.emit_func(f)
        if self.mod.data:
            self.lbl(".data")
            for sym, blob in self.mod.data.items():
                self.lbl(".p2align 3")
                self.lbl(f"{sym}:")
                # Emit numerical bytes rather than GAS/COFF-specific escaping.
                for start in range(0, len(blob), 32):
                    self.op(".byte " + ", ".join(str(n) for n in blob[start:start + 32]))
        return "\n".join(self.lines) + "\n"


def compile_module(mod):
    return WindowsEmitter(mod).emit_module() + Path(__file__).with_name("windows_aarch64_runtime.s").read_text(encoding="utf-8")
