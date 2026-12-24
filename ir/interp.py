"""The IR interpreter — the reference implementation of the IR semantics.

It has three identities, none of them a bonus:

1. **The A implementation of the two-implementations rule.** Without it you cannot prove that the shape of the IR
   is self-consistent; you only find out after the backend is written that "this instruction cannot be generated".
2. **A bisection tool.** For the same IR: interpreter right, backend wrong → the bug is in the backend; both
   wrong → the bug is in the frontend's lowering. Without it you can only guess.
3. **Immediate feedback when writing IR by hand.** Change one line and see the result, no wait.

The integer semantics are fixed: 64-bit signed, two's complement, division truncating toward zero.
This has to agree with the rules in spec/ — off by a little and self-hosting grows ghost stories.
"""

from __future__ import annotations

import errno
import math
import os
import select
import socket
import struct
import sys
import time
from fractions import Fraction
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ir.model import (
    SYS_NAMES,
    Alloca, Binop, Branch, Call, Const, Copy, Global, Jump, Label, Load,
    Module, Ret, Store, Syscall, Val,
)


class IRRuntimeError(Exception):
    """An IR run-time error: out of bounds, division by zero, an undefined symbol."""


# The alloca stack grows down from the top of the memory, the data segment grows up from the bottom, and the
# middle is left unused. The layout has no special meaning — it only keeps the two from colliding.
DATA_BASE = 0x10000
MIN_HEAP = 1 << 16


MASK = (1 << 64) - 1
SIGN = 1 << 63


def i64(x: int) -> int:
    """Squeeze Python's arbitrary-precision integer back into 64-bit two's complement."""
    x &= MASK
    return x - (1 << 64) if x & SIGN else x


class Memory:
    """Linear memory. 16 MiB by default — enough for the zincar compiler's own source, the token table and the
    IR, and large enough that an out-of-bounds write most likely hits something else instead of passing silently.
    """

    def __init__(self, size: int = 16 << 20):
        self.buf = bytearray(size)

    def _addr(self, base: int, off: int, n: int = 8) -> int:
        a = base + off
        if a < 0 or a + n > len(self.buf):
            raise IRRuntimeError(f"Memory out of bounds: 0x{a:x} (capacity {len(self.buf)})")
        return a

    def load(self, base: int, off: int, width: int = 8) -> int:
        a = self._addr(base, off, width)
        # With width=1 it is zero-extended: the IR's load1 always returns 0..255; the signedness is
        # handled by the frontend with a sign-extension instruction.
        if width == 1:
            return self.buf[a]
        return int.from_bytes(self.buf[a:a + width], "little",
                              signed=(width == 8))

    def store(self, base: int, off: int, v: int, width: int = 8) -> None:
        a = self._addr(base, off, width)
        if width == 1:
            self.buf[a] = v & 255
            return
        self.buf[a:a + width] = (v & ((1 << (8 * width)) - 1)).to_bytes(width, "little")

    def read(self, addr: int, n: int) -> bytes:
        a = self._addr(addr, 0, n)
        return bytes(self.buf[a:a + n])

    def write(self, addr: int, blob: bytes) -> None:
        a = self._addr(addr, 0, len(blob))
        self.buf[a:a + len(blob)] = blob

    def cstr(self, addr: int) -> str:
        """Read up to the 0. The syscall open needs this."""
        a = self._addr(addr, 0, 1)
        end = self.buf.find(b"\0", a)
        if end < 0:
            raise IRRuntimeError(f"String 0x{a:x} has no terminator")
        return self.buf[a:end].decode("utf-8", "surrogateescape")


# ---- IEEE-754 binary32 helpers (exact quotient rounding) ----

F32_QNAN = 0x7FC00000
F64_QNAN = 0x7FF8000000000000


def _f32_decode(bits: int):
    bits &= 0xFFFFFFFF
    sign = (bits >> 31) & 1
    exp = (bits >> 23) & 0xFF
    frac = bits & 0x7FFFFF
    if exp == 0xFF:
        if frac:
            return sign, "nan", None
        return sign, "inf", None
    if exp == 0:
        if frac == 0:
            return sign, "zero", None
        return sign, "finite", Fraction(frac, 1 << 149)
    sig = (1 << 23) | frac
    shift = exp - 150
    if shift >= 0:
        return sign, "finite", Fraction(sig << shift)
    return sign, "finite", Fraction(sig, 1 << (-shift))


def _f64_decode(bits: int):
    bits &= MASK
    sign = (bits >> 63) & 1
    exp = (bits >> 52) & 0x7FF
    frac = bits & ((1 << 52) - 1)
    if exp == 0x7FF:
        if frac:
            return sign, "nan", None
        return sign, "inf", None
    if exp == 0:
        if frac == 0:
            return sign, "zero", None
        return sign, "finite", Fraction(frac, 1 << 1074)
    sig = (1 << 52) | frac
    shift = exp - 1075
    if shift >= 0:
        return sign, "finite", Fraction(sig << shift)
    return sign, "finite", Fraction(sig, 1 << (-shift))


def _f32_round(value: Fraction, sign: int) -> int:
    """Round a positive exact Fraction to binary32 with ties-to-even."""
    if value == 0:
        return sign << 31
    num = value.numerator
    den = value.denominator
    e = num.bit_length() - den.bit_length()
    if e >= 0:
        if num < (den << e):
            e -= 1
    elif (num << (-e)) < den:
        e -= 1

    def scaled_round(shift: int) -> int:
        if shift >= 0:
            n = num << shift
            d = den
        else:
            n = num
            d = den << (-shift)
        q, r = divmod(n, d)
        twice = r << 1
        if twice > d or (twice == d and (q & 1)):
            q += 1
        return q

    if e >= -126:
        q = scaled_round(23 - e)
        if q == (1 << 24):
            q >>= 1
            e += 1
        if e > 127:
            return (sign << 31) | (0xFF << 23)
        return (sign << 31) | ((e + 127) << 23) | (q - (1 << 23))
    q = scaled_round(149)
    if q == 0:
        return sign << 31
    if q >= (1 << 23):
        return (sign << 31) | (1 << 23)
    return (sign << 31) | q


def _f64_round(value: Fraction, sign: int) -> int:
    """Round a positive exact Fraction to binary64 with ties-to-even."""
    if value == 0:
        return sign << 63
    num = value.numerator
    den = value.denominator
    e = num.bit_length() - den.bit_length()
    if e >= 0:
        if num < (den << e):
            e -= 1
    elif (num << (-e)) < den:
        e -= 1

    def scaled_round(shift: int) -> int:
        if shift >= 0:
            n = num << shift
            d = den
        else:
            n = num
            d = den << (-shift)
        q, r = divmod(n, d)
        twice = r << 1
        if twice > d or (twice == d and (q & 1)):
            q += 1
        return q

    if e >= -1022:
        q = scaled_round(52 - e)
        if q == (1 << 53):
            q >>= 1
            e += 1
        if e > 1023:
            return (sign << 63) | (0x7FF << 52)
        return (sign << 63) | ((e + 1023) << 52) | (q - (1 << 52))
    q = scaled_round(1074)
    if q == 0:
        return sign << 63
    if q >= (1 << 52):
        return (sign << 63) | (1 << 52)
    return (sign << 63) | q


def _f64_to_float(bits: int) -> float:
    return struct.unpack("<d", (bits & MASK).to_bytes(8, "little"))[0]


def _f32_to_float(bits: int) -> float:
    return struct.unpack("<f", (bits & 0xFFFFFFFF).to_bytes(4, "little"))[0]


def _f32_from_f64_bits(bits: int) -> int:
    sign, kind, value = _f64_decode(bits)
    if kind == "nan":
        return F32_QNAN
    if kind == "inf":
        return (sign << 31) | (0xFF << 23)
    if kind == "zero":
        return sign << 31
    return _f32_round(value, sign)


def _f64_from_f32_bits(bits: int) -> int:
    bits &= 0xFFFFFFFF
    sign = (bits >> 31) & 1
    exp = (bits >> 23) & 0xFF
    frac = bits & 0x7FFFFF
    if exp == 0xFF:
        if frac:
            return F64_QNAN
        return (sign << 63) | (0x7FF << 52)
    if exp == 0:
        if frac == 0:
            return sign << 63
        k = frac.bit_length() - 1
        d_exp = (k - 149) + 1023
        d_frac = (frac - (1 << k)) << (52 - k)
        return (sign << 63) | (d_exp << 52) | d_frac
    return (sign << 63) | ((exp + 896) << 52) | (frac << 29)


def _f64_sqrt(bits: int) -> int:
    """Correctly rounded binary64 square root, ties-to-even.

    Matches the hardware instruction's value for every input. NaN payload and
    sign follow the ordinary-arithmetic rule in spec/f64.md ("unspecified"):
    a quiet NaN is returned, and cross-backend comparisons use the value, not
    the payload bits.
    """
    sign, kind, value = _f64_decode(bits)
    if kind == "nan":
        return F64_QNAN
    if kind == "zero":
        return bits & MASK
    if sign:
        # Negative finite or -inf: invalid, quiet NaN.
        return F64_QNAN
    if kind == "inf":
        return bits & MASK
    return _f64_round_sqrt(value.numerator, value.denominator)


def _f64_round_sqrt(num: int, den: int) -> int:
    """Round sqrt(num/den) to binary64 nearest-even for positive num/den."""
    # Find e such that 2^e <= sqrt(num/den) < 2^(e+1).
    # Compare sqrt(num/den) with 2^e  <=>  num/den with 2^(2e).
    e = (num.bit_length() - den.bit_length()) // 2
    def ge_pow2(k: int) -> bool:
        # sqrt(num/den) >= 2^k  <=>  num/den >= 2^(2k)
        if 2 * k >= 0:
            return num >= (den << (2 * k))
        return (num << (-2 * k)) >= den
    while not ge_pow2(e):
        e -= 1
    while ge_pow2(e + 1):
        e += 1

    def scaled_round(shift: int) -> int:
        # q = floor(sqrt(num/den) * 2^shift), then round ties to even on the
        # remainder by comparing sqrt with the midpoint q+1/2.
        if shift >= 0:
            n, d = num << (2 * shift), den
        else:
            n, d = num, den << (-2 * shift)
        q = math.isqrt(n // d)
        # Compare sqrt(n/d) with q + 1/2: sqrt(n/d) > q+1/2 <=> n/d > (q+1/2)^2.
        lhs = 4 * n
        rhs = d * (4 * q * q + 4 * q + 1)
        if lhs > rhs or (lhs == rhs and (q & 1)):
            q += 1
        return q

    if e >= -1022:
        q = scaled_round(52 - e)
        if q == (1 << 53):
            q >>= 1
            e += 1
        if e > 1023:
            return 0x7FF << 52
        return ((e + 1023) << 52) | (q - (1 << 52))
    q = scaled_round(1074)
    if q == 0:
        return 0
    if q >= (1 << 52):
        return 1 << 52
    return q


def _apply_f32_op(op: str, a: int, b: int) -> int:
    if op == "f32.i64":
        n = i64(a)
        sign = 1 if n < 0 else 0
        mag = -n if n < 0 else n
        if mag == 0:
            return 0
        return _f32_round(Fraction(mag), sign)
    if op == "f32.to_i64.in_range":
        sign, kind, value = _f32_decode(a)
        if kind == "nan" or kind == "inf":
            raise IRRuntimeError("f32.to_i64.in_range out of range")
        if kind == "zero":
            return 0
        q = value.numerator // value.denominator
        if sign:
            q = -q
        if q < -(1 << 63) or q >= (1 << 63):
            raise IRRuntimeError("f32.to_i64.in_range out of range")
        return i64(q)
    if op == "f32.from_f64":
        return _f32_from_f64_bits(a)
    if op == "f64.from_f32":
        return i64(_f64_from_f32_bits(a))
    if op in ("f32.lt", "f32.le", "f32.gt", "f32.ge", "f32.eq", "f32.ne"):
        fa = _f32_to_float(a)
        fb = _f32_to_float(b)
        if op == "f32.lt":
            return int(fa < fb)
        if op == "f32.le":
            return int(fa <= fb)
        if op == "f32.gt":
            return int(fa > fb)
        if op == "f32.ge":
            return int(fa >= fb)
        if op == "f32.eq":
            return int(fa == fb)
        return int(fa != fb)

    sa, ka, va = _f32_decode(a)
    sb, kb, vb = _f32_decode(b)
    if op == "f32.add" or op == "f32.sub":
        if op == "f32.sub":
            sb ^= 1
        if ka == "nan" or kb == "nan":
            return F32_QNAN
        if ka == "inf" or kb == "inf":
            if ka == "inf" and kb == "inf":
                if sa != sb:
                    return F32_QNAN
                return (sa << 31) | (0xFF << 23)
            if ka == "inf":
                return (sa << 31) | (0xFF << 23)
            return (sb << 31) | (0xFF << 23)
        if ka == "zero" and kb == "zero":
            if sa == 1 and sb == 1:
                return 0x80000000
            return 0
        xa = Fraction(0) if ka == "zero" else va
        xb = Fraction(0) if kb == "zero" else vb
        if sa:
            xa = -xa
        if sb:
            xb = -xb
        total = xa + xb
        if total == 0:
            return 0
        sign = 1 if total < 0 else 0
        if sign:
            total = -total
        return _f32_round(total, sign)

    if op == "f32.mul":
        sign = sa ^ sb
        if ka == "nan" or kb == "nan":
            return F32_QNAN
        if (ka == "inf" and kb == "zero") or (ka == "zero" and kb == "inf"):
            return F32_QNAN
        if ka == "inf" or kb == "inf":
            return (sign << 31) | (0xFF << 23)
        if ka == "zero" or kb == "zero":
            return sign << 31
        return _f32_round(va * vb, sign)

    if op == "f32.div":
        sign = sa ^ sb
        if ka == "nan" or kb == "nan":
            return F32_QNAN
        if (ka == "inf" and kb == "inf") or (ka == "zero" and kb == "zero"):
            return F32_QNAN
        if ka == "inf":
            return (sign << 31) | (0xFF << 23)
        if kb == "inf":
            return sign << 31
        if kb == "zero":
            return (sign << 31) | (0xFF << 23)
        if ka == "zero":
            return sign << 31
        return _f32_round(va / vb, sign)

    raise IRRuntimeError(f"Unknown operator: {op!r}")


def _apply_f64_op(op: str, a: int, b: int) -> int:
    if op == "f64.i64":
        n = i64(a)
        sign = 1 if n < 0 else 0
        mag = -n if n < 0 else n
        if mag == 0:
            return 0
        return _f64_round(Fraction(mag), sign)
    if op == "f64.to_i64.in_range":
        sign, kind, value = _f64_decode(a)
        if kind == "nan" or kind == "inf":
            raise IRRuntimeError("f64.to_i64.in_range out of range")
        if kind == "zero":
            return 0
        q = value.numerator // value.denominator
        if sign:
            q = -q
        if q < -(1 << 63) or q >= (1 << 63):
            raise IRRuntimeError("f64.to_i64.in_range out of range")
        return i64(q)
    if op == "f64.from_f32":
        return i64(_f64_from_f32_bits(a))
    if op == "f64.sqrt":
        return _f64_sqrt(a)
    if op in ("f64.lt", "f64.le", "f64.gt", "f64.ge", "f64.eq", "f64.ne"):
        fa = _f64_to_float(a)
        fb = _f64_to_float(b)
        if op == "f64.lt":
            return int(fa < fb)
        if op == "f64.le":
            return int(fa <= fb)
        if op == "f64.gt":
            return int(fa > fb)
        if op == "f64.ge":
            return int(fa >= fb)
        if op == "f64.eq":
            return int(fa == fb)
        return int(fa != fb)

    sa, ka, va = _f64_decode(a)
    sb, kb, vb = _f64_decode(b)
    if op == "f64.add" or op == "f64.sub":
        if op == "f64.sub":
            sb ^= 1
        if ka == "nan" or kb == "nan":
            return F64_QNAN
        if ka == "inf" or kb == "inf":
            if ka == "inf" and kb == "inf":
                if sa != sb:
                    return F64_QNAN
                return (sa << 63) | (0x7FF << 52)
            if ka == "inf":
                return (sa << 63) | (0x7FF << 52)
            return (sb << 63) | (0x7FF << 52)
        if ka == "zero" and kb == "zero":
            if sa == 1 and sb == 1:
                return 1 << 63
            return 0
        xa = Fraction(0) if ka == "zero" else va
        xb = Fraction(0) if kb == "zero" else vb
        if sa:
            xa = -xa
        if sb:
            xb = -xb
        total = xa + xb
        if total == 0:
            return 0
        sign = 1 if total < 0 else 0
        if sign:
            total = -total
        return _f64_round(total, sign)

    if op == "f64.mul":
        sign = sa ^ sb
        if ka == "nan" or kb == "nan":
            return F64_QNAN
        if (ka == "inf" and kb == "zero") or (ka == "zero" and kb == "inf"):
            return F64_QNAN
        if ka == "inf" or kb == "inf":
            return (sign << 63) | (0x7FF << 52)
        if ka == "zero" or kb == "zero":
            return sign << 63
        return i64(_f64_round(va * vb, sign))

    if op == "f64.div":
        sign = sa ^ sb
        if ka == "nan" or kb == "nan":
            return F64_QNAN
        if (ka == "inf" and kb == "inf") or (ka == "zero" and kb == "zero"):
            return F64_QNAN
        if ka == "inf":
            return (sign << 63) | (0x7FF << 52)
        if kb == "inf":
            return sign << 63
        if kb == "zero":
            return (sign << 63) | (0x7FF << 52)
        if ka == "zero":
            return sign << 63
        return i64(_f64_round(va / vb, sign))

    raise IRRuntimeError(f"Unknown operator: {op!r}")


def apply_binop(op: str, a: int, b: int) -> int:
    if op == "+":
        return i64(a + b)
    if op == "-":
        return i64(a - b)
    if op == "*":
        return i64(a * b)
    if op == "/":
        if b == 0:
            raise IRRuntimeError("integer division by zero")
        q = abs(a) // abs(b)
        return i64(-q if (a < 0) != (b < 0) else q)
    if op == "%":
        if b == 0:
            raise IRRuntimeError("integer modulo zero")
        r = abs(a) % abs(b)
        return i64(-r if a < 0 else r)
    if op == "&":
        return i64(a & b)
    if op == "|":
        return i64(a | b)
    if op == "^":
        return i64(a ^ b)
    if op == "<<":
        return i64(a << (b & 63))
    if op == ">>":                      # an arithmetic shift, as C implementations conventionally do
        return i64(a >> (b & 63))
    if op == "u64.ushr":                # logical right shift of the 64-bit pattern
        return i64((a & MASK) >> (b & 63))
    if op == "u64.udiv":
        ub = b & MASK
        if ub == 0:
            raise IRRuntimeError("integer division by zero")
        return i64((a & MASK) // ub)
    if op == "u64.urem":
        ub = b & MASK
        if ub == 0:
            raise IRRuntimeError("integer modulo zero")
        return i64((a & MASK) % ub)
    if op == "u64.ult":
        return int((a & MASK) < (b & MASK))
    if op == "<":
        return int(a < b)
    if op == "<=":
        return int(a <= b)
    if op == ">":
        return int(a > b)
    if op == ">=":
        return int(a >= b)
    if op == "==":
        return int(a == b)
    if op == "!=":
        return int(a != b)
    if op.startswith("f64."):
        return i64(_apply_f64_op(op, a, b))
    if op.startswith("f32.") or op == "f64.from_f32":
        return _apply_f32_op(op, a, b)
    raise IRRuntimeError(f"Unknown operator: {op!r}")


class ExitRequest(Exception):
    """syscall exit. It is the only syscall that does not return, so an exception expresses it."""

    def __init__(self, code: int):
        super().__init__(code)
        self.code = code


# The parser emits these concrete immutable instruction classes. Resolve
# the class once per instruction dispatch instead of repeatedly asking
# isinstance for each preceding opcode. Preserve the old subclass order
# for programmatically supplied IR, including its unknown-op diagnostic.
_INSTRUCTION_CLASSES = (Label, Const, Copy, Binop, Load, Store, Alloca, Global,
                        Jump, Branch, Call, Syscall, Ret)
_INSTRUCTION_KIND = {cls: cls for cls in _INSTRUCTION_CLASSES}


class Interp:
    MAX_DEPTH = 4000

    def __init__(self, mod: Module, mem: Memory | None = None):
        self.mod = mod
        self.mem = mem or Memory()
        self.depth = 0
        self.sp = len(self.mem.buf)

        # The static data segment: laid out from DATA_BASE upwards, symbol name → absolute address
        self.globals: dict[str, int] = {}
        cur = DATA_BASE
        for sym, blob in mod.data.items():
            self.mem.write(cur, blob)
            self.globals[sym] = cur
            cur += len(blob)
        self.data_end = cur
        self.mem_floor = (self.data_end + MIN_HEAP + 15) & ~15
        self.mem_top = self.mem_floor
        self.mappings = {}

        # Directory state mirrors each opened descriptor's cursor, not a reopened path.
        self.fd_paths = {}
        self.dir_iters = {}
        self.dir_pending = {}
        self.dir_errors = {}
        self.syscalls = {
            "read": self._sys_read,
            "write": self._sys_write,
            "open": self._sys_open,
            "close": self._sys_close,
            "exit": self._sys_exit,
            "fork": self._sys_fork,
            "execve": self._sys_execve,
            "wait4": self._sys_wait4,
            "pipe": self._sys_pipe,
            "dup2": self._sys_dup2,
            "getpid": self._sys_getpid,
            "stat": self._sys_stat,
            "getdents": self._sys_getdents,
            "getcwd": self._sys_getcwd,
            "create": self._sys_create,
            "rename": self._sys_rename,
            "mem_alloc": self._sys_mem_alloc,
            "mem_free": self._sys_mem_free,
            "lock_open": self._sys_lock_open,
            "monotonic_ns": self._sys_monotonic_ns,
            "open_append": self._sys_open_append,
            "sleep_ms": self._sys_sleep_ms,
            "open_dir": self._sys_open_dir,
            "realtime": self._sys_realtime,
            "set_cloexec": self._sys_set_cloexec,
            "create_exclusive": self._sys_create_exclusive,
            "local_tcp_open": self._sys_local_tcp_open,
            "local_tcp_step": self._sys_local_tcp_step,
            "unlink": self._sys_unlink,
        }

    # --- syscalls: really executed, not simulated ---
    #
    # The interpreter does not run "as if it were a program", it runs a real program. That is what makes the
    # self-hosting verification meaningful: the same IR can build a compiler in the interpreter and on bare metal.

    def _sys_local_tcp_open(self) -> int:
        if os.name == "nt":
            return -38
        try:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
                sock.setblocking(False)
                # Python sockets are non-inheritable by default.
                return sock.detach()
        except OSError as error:
            return -error.errno

    @staticmethod
    def _local_tcp_status(error: int) -> int:
        if error in (0, errno.EISCONN):
            return 1
        if error in (errno.ECONNREFUSED, errno.ETIMEDOUT):
            return 0
        if error in (errno.EINPROGRESS, errno.EALREADY, errno.EINTR):
            return 2
        return -error

    def _sys_local_tcp_step(self, fd: int, arg: int, step: int) -> int:
        if os.name == "nt":
            return -38
        if step == 3:
            return self._sys_close(fd)
        if ((step == 0 and not 1 <= arg <= 65535)
                or (step == 1 and not 0 <= arg <= 60000) or step not in (0, 1, 2)):
            return -22
        try:
            if step == 1:
                poller = select.poll()
                poller.register(fd, select.POLLOUT)
                return int(bool(poller.poll(arg)))
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM, fileno=fd)
            try:
                if step == 0:
                    return self._local_tcp_status(sock.connect_ex(("127.0.0.1", arg)))
                return self._local_tcp_status(sock.getsockopt(socket.SOL_SOCKET, socket.SO_ERROR))
            finally:
                sock.detach()  # only the explicit close step owns this descriptor
        except OSError as error:
            return -error.errno

    def _sys_mem_alloc(self, size: int) -> int:
        # Simulate anonymously mapped, zeroed memory within the fixed IR address space.
        if size <= 0:
            return -22
        start = self.mem_floor
        for base, length in sorted(self.mappings.items()):
            if start + size <= base:
                break
            start = (base + length + 15) & ~15
        if start + size > self.sp:
            return -12
        self.mem.buf[start:start + size] = bytes(size)
        self.mappings[start] = size
        self.mem_top = max(self.mem_top, start + size)
        return start

    def _sys_mem_free(self, base: int, size: int) -> int:
        if self.mappings.get(base) != size:
            return -22
        del self.mappings[base]
        self.mem_top = max((p + n for p, n in self.mappings.items()), default=self.mem_floor)
        return 0

    def _sys_write(self, fd: int, buf: int, n: int) -> int:
        if n < 0:
            return -22                       # EINVAL
        blob = self.mem.read(buf, n)
        try:
            return os.write(fd, blob)        # a partial write is legal; report the actual count
        except OSError as e:
            return -e.errno

    def _sys_read(self, fd: int, buf: int, n: int) -> int:
        if n < 0:
            return -22
        try:
            blob = os.read(fd, n)
        except OSError as e:
            return -e.errno
        self.mem.write(buf, blob)
        return len(blob)

    def _sys_monotonic_ns(self) -> int:
        """Monotonic nanoseconds; non-negative on success, negative errno on failure."""
        try:
            return time.monotonic_ns()
        except OSError as e:
            return -e.errno

    def _sys_realtime(self, out: int) -> int:
        if out == 0:
            return -14
        try:
            seconds, nanos = divmod(time.time_ns(), 1_000_000_000)
        except OSError as e:
            return -(e.errno or 5)
        if not -(1 << 63) <= seconds < 1 << 63:
            return -75
        self.mem.write(out, seconds.to_bytes(8, "little", signed=True) +
                       nanos.to_bytes(8, "little", signed=True))
        return 0

    def _sys_sleep_ms(self, ms: int) -> int:
        if not 0 < ms <= 60_000:
            return -22
        try:
            time.sleep(ms / 1000)
        except OSError as e:
            return -(e.errno or 5)
        return 0

    def _sys_open(self, path: int, flags: int) -> int:
        try:
            name = self.mem.cstr(path)
            fd = os.open(name, flags, 0o644)
            self.fd_paths[fd] = name
            return fd
        except OSError as e:
            return -e.errno

    def _sys_open_dir(self, path: int) -> int:
        # Do not emulate a Windows directory HANDLE by reopening a name:
        # that changes which object is enumerated in a rename race.
        if os.name == "nt" or os.scandir not in os.supports_fd:
            return -38                       # ENOSYS, normalized
        try:
            name = self.mem.cstr(path)
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC
            fd = os.open(name, flags)
            self.fd_paths[fd] = name
            return fd
        except OSError as e:
            return -e.errno

    def _sys_create(self, path: int, mode: int) -> int:
        """create-or-truncate, write-only. Returns the fd like sys_open, negative on failure.

        mode is the POSIX permission bits; the process umask applies, exactly as on the targets.
        """
        try:
            name = self.mem.cstr(path)
            flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, "O_BINARY", 0)
            fd = os.open(name, flags, 0o666 if os.name == "nt" else mode)
            self.fd_paths[fd] = name
            return fd
        except OSError as e:
            return -e.errno

    @staticmethod
    def _win_errno(code: int) -> int:
        return {2: errno.ENOENT, 3: errno.ENOENT, 5: errno.EACCES, 6: errno.EBADF,
                80: errno.EEXIST, 183: errno.EEXIST}.get(code, errno.EIO)

    def _win_open_append(self, name: str) -> int:
        """CreateFileW(OPEN_ALWAYS, FILE_APPEND_DATA, ...) wrapped as a CRT binary fd.

        The OS handle owns append semantics; the CRT descriptor is binary but has no
        _O_APPEND flag, and joins the normal fd_paths/open-write-close lifecycle.
        """
        import ctypes
        import msvcrt
        from ctypes import wintypes
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        create_file = kernel32.CreateFileW
        create_file.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                wintypes.LPVOID, wintypes.DWORD, wintypes.DWORD,
                                wintypes.HANDLE]
        create_file.restype = wintypes.HANDLE
        share = 0x1 | 0x2 | 0x4          # read | write | delete
        handle = create_file(name, 0x0004, share, None, 4, 0x80, None)
        invalid = wintypes.HANDLE(-1).value
        if not handle or handle == invalid:
            return -self._win_errno(ctypes.get_last_error())
        try:
            # Access comes from the handle (FILE_APPEND_DATA); only request binary
            # mode, never CRT _O_APPEND (which would seek before each write).
            return msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
        except OSError as e:
            close = kernel32.CloseHandle
            close.argtypes = [wintypes.HANDLE]
            close.restype = wintypes.BOOL
            close(handle)
            return -(e.errno or errno.EIO)

    def _sys_open_append(self, path: int, mode: int) -> int:
        """Open/create in place, write-only append; every write goes to EOF. Returns fd or -errno."""
        if path == 0:
            return -14                       # EFAULT
        try:
            name = self.mem.cstr(path)
            if os.name == "nt":
                fd = self._win_open_append(name)
                if fd < 0:
                    return fd
            else:
                fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_APPEND, mode)
            self.fd_paths[fd] = name
            return fd
        except OSError as e:
            return -e.errno

    def _sys_create_exclusive(self, path: int, mode: int) -> int:
        if os.name == "nt":
            return -errno.ENOSYS
        if path == 0:
            return -errno.EFAULT
        try:
            name = self.mem.cstr(path)
            fd = os.open(name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_CLOEXEC, mode)
            self.fd_paths[fd] = name
            return fd
        except OSError as e:
            return -e.errno

    def _sys_unlink(self, path: int) -> int:
        if path == 0:
            return -errno.EFAULT
        try:
            os.unlink(self.mem.cstr(path))
            return 0
        except OSError as e:
            return -e.errno

    def _sys_rename(self, src: int, dst: int) -> int:
        """POSIX rename: atomic within a filesystem, replaces an existing destination."""
        try:
            old = self.mem.cstr(src)
            new = self.mem.cstr(dst)
            os.rename(old, new)
        except OSError as e:
            return -e.errno
        # An open directory fd follows the moved path.
        for fd, p in list(self.fd_paths.items()):
            if p == old:
                self.fd_paths[fd] = new
        return 0

    def _sys_stat(self, path: int, out: int) -> int:
        """The normalized primitive: 32 bytes at `out` (spec §3.11).

        mode u64 (+0), size i64 (+8), mtime sec i64 (+16), mtime nsec i64 (+24).
        The interpreter is the reference; the backends copy the same four fields out of the
        target's raw stat structure.
        """
        if path == 0 or out == 0:
            return -14                       # EFAULT
        try:
            st = os.stat(self.mem.cstr(path))
        except OSError as e:
            return -e.errno
        ns = st.st_mtime_ns
        self.mem.store(out, 0, st.st_mode, 8)
        self.mem.store(out, 8, st.st_size, 8)
        self.mem.store(out, 16, ns // 1_000_000_000, 8)
        self.mem.store(out, 24, ns % 1_000_000_000, 8)
        return 0

    def _sys_lock_open(self, path: int, out: int) -> int:
        """Normalized exclusive lock: 0 acquired (handle written at out), 1 busy, negative errno.

        The handle is a real open descriptor; closing it or process exit releases the
        lock. The lock file is opened in place (created if missing, never truncated) and
        is never unlinked to release the lock.
        """
        if path == 0 or out == 0:
            return -14
        name = self.mem.cstr(path)
        flags = os.O_RDWR | os.O_CREAT
        if hasattr(os, "O_CLOEXEC"):
            flags |= os.O_CLOEXEC
        try:
            fd = os.open(name, flags, 0o600)
        except OSError as e:
            return -e.errno
        try:
            if os.name == "nt":
                busy = self._win_try_lock(fd)
            else:
                import fcntl
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                except OSError as e:
                    if e.errno in (errno.EAGAIN, getattr(errno, "EWOULDBLOCK", errno.EAGAIN),
                                   errno.EACCES):
                        busy = True
                    else:
                        raise
                else:
                    busy = False
        except OSError as e:
            os.close(fd)
            return -e.errno
        if busy:
            os.close(fd)
            return 1
        self.fd_paths[fd] = name
        self.mem.store(out, 0, fd, 8)
        return 0

    def _win_try_lock(self, fd: int) -> bool:
        import ctypes
        import msvcrt
        from ctypes import wintypes
        class Overlapped(ctypes.Structure):
            _fields_ = [("Internal", ctypes.c_void_p), ("InternalHigh", ctypes.c_void_p),
                        ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD),
                        ("hEvent", wintypes.HANDLE)]
        ov = Overlapped()
        handle = msvcrt.get_osfhandle(fd)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        lock_file_ex = kernel32.LockFileEx
        lock_file_ex.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD,
                                 wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        lock_file_ex.restype = wintypes.BOOL
        ok = lock_file_ex(wintypes.HANDLE(handle), 3, 0, 1, 0, ctypes.byref(ov))
        if ok:
            return False
        err = ctypes.get_last_error()
        if err in (32, 33):
            return True
        mapped = {2: errno.ENOENT, 3: errno.ENOENT, 5: errno.EACCES, 6: errno.EBADF,
                  80: errno.EEXIST, 183: errno.EEXIST}.get(err, errno.EIO)
        raise OSError(mapped, "LockFileEx")

    def _sys_close(self, fd: int) -> int:
        self.fd_paths.pop(fd, None)
        entries = self.dir_iters.pop(fd, None)
        self.dir_pending.pop(fd, None)
        self.dir_errors.pop(fd, None)
        error = 0
        if entries is not None:
            try:
                entries.close()
            except OSError as e:
                error = -e.errno
        try:
            os.close(fd)
            return error
        except OSError as e:
            return -e.errno

    def _sys_exit(self, code: int) -> int:
        raise ExitRequest(code & 0xFF)

    def _sys_getdents(self, fd: int, buf: int, cap: int) -> int:
        """The normalized directory stream: [namelen u8][type u8][name bytes][NUL], packed.

        The kernel's own dirents differ per target (and Darwin also needs a writable offset
        slot); the interpreter reads through os.scandir and writes the same normalized stream
        the backends produce. A record that does not fit is carried to the next call, so no
        entry is lost.
        """
        if buf == 0:
            return -14                       # EFAULT
        if cap <= 0:
            return 0
        if os.name == "nt" or os.scandir not in os.supports_fd:
            return -38                       # ENOSYS, normalized
        if fd in self.dir_errors:
            return self.dir_errors[fd]
        it = self.dir_iters.get(fd)
        if it is None:
            try:
                it = os.scandir(fd)
            except OSError as e:
                return -e.errno
            self.dir_iters[fd] = it
            self.dir_pending[fd] = None
        out = 0
        while out < cap:
            ent = self.dir_pending.get(fd)
            if ent is None:
                try:
                    ent = next(it)
                except StopIteration:
                    return out
                except OSError as e:
                    self.dir_errors[fd] = -e.errno
                    return out if out else -e.errno
            raw = os.fsencode(ent.name)
            if len(raw) > 255:
                self.dir_pending[fd] = ent
                return out if out else -36  # packed name exceeds a u8 width
            rec = 3 + len(raw)
            if out + rec > cap:
                self.dir_pending[fd] = ent
                return out if out else -errno.EINVAL
            kind = 0
            try:
                if ent.is_dir(follow_symlinks=False):
                    kind = 4
                elif ent.is_file(follow_symlinks=False):
                    kind = 8
                elif ent.is_symlink():
                    kind = 10
            except OSError:
                kind = 0
            self.mem.store(buf, out, len(raw), 1)
            self.mem.store(buf, out + 1, kind, 1)
            self.mem.write(buf + out + 2, raw + b"\0")
            out += rec
            self.dir_pending[fd] = None
        return out

    def _sys_getcwd(self, buf: int, size: int) -> int:
        """The absolute path and its trailing NUL; 0 on success, negative on failure.

        The buffer rule is target-independent: at least PATH_MAX (1024) bytes and not null.
        macOS' F_GETPATH always writes 1024 bytes, and both backends enforce the same minimum
        so the contract (and this implementation) does not depend on the target.
        """
        if buf == 0:
            return -14                       # EFAULT
        if size < 1024:
            return -34                       # ERANGE
        data = os.getcwd().encode() + b"\0"
        if len(data) > size:
            return -34
        self.mem.write(buf, data)
        return 0

    def _sys_fork(self) -> int:
        if not hasattr(os, "fork"):
            return -38
        try:
            return os.fork()
        except OSError as e:
            return -e.errno

    def _sys_execve(self, path: int, argv: int, envp: int) -> int:
        args = self._read_argv(argv)
        env = {}
        for entry in self._read_argv(envp):
            key, sep, value = entry.partition("=")
            if not sep or not key or key in env:
                return -22
            env[key] = value
        try:
            os.execve(self.mem.cstr(path), args, env)
        except OSError as e:
            return -e.errno
        except ValueError:
            return -22
        return 0

    def _read_argv(self, argv: int) -> list[str]:
        out = []
        while True:
            ptr = self.mem.load(argv, 0, 8)
            if ptr == 0:
                break
            out.append(self.mem.cstr(ptr))
            argv += 8
        return out

    def _sys_wait4(self, pid: int, status: int, options: int, rusage: int) -> int:
        try:
            wpid, st = os.waitpid(pid, options)
        except ChildProcessError:
            return -10          # ECHILD
        except OSError as e:
            return -e.errno
        if status:
            self.mem.store(status, 0, st, 4)
        return wpid

    def _sys_pipe(self, fds: int) -> int:
        try:
            r, w = os.pipe()
        except OSError as e:
            return -e.errno
        self.mem.store(fds, 0, r, 4)
        self.mem.store(fds, 4, w, 4)
        return 0

    def _sys_set_cloexec(self, fd: int) -> int:
        try:
            os.set_inheritable(fd, False)
            return 0
        except OSError as e:
            return -e.errno

    def _sys_dup2(self, oldfd: int, newfd: int) -> int:
        try:
            os.dup2(oldfd, newfd)
        except OSError as e:
            return -e.errno
        return newfd

    def _sys_getpid(self) -> int:
        return os.getpid()

    def call(self, name: str, args: list[int]) -> int:
        f = self.mod.funcs.get(name)
        if f is None:
            raise IRRuntimeError(f"Call to undefined function: {name}")
        if len(args) != f.params:
            raise IRRuntimeError(
                f"{name} expects {f.params} arguments, but got {len(args)}")

        self.depth += 1
        if self.depth > self.MAX_DEPTH:
            raise IRRuntimeError(f"Call stack exceeds {self.MAX_DEPTH} levels")
        try:
            return self._run(f, args)
        finally:
            self.depth -= 1

    def _run(self, f, args: list[int]) -> int:
        # Temporaries and parameters have separate integer-keyed namespaces.
        # Avoid manufacturing a tuple on each read or write of a frame value.
        temps: dict[int, int] = {}
        params: dict[int, int] = {}
        env = (temps, params)
        for i, a in enumerate(args):
            params[i] = i64(a)

        # Decode instruction kinds once per invocation, rather than inside the
        # execution loop. Each recursive call still has its own frame and labels.
        body = []
        labels = {}
        for i, ins in enumerate(f.body):
            kind = _INSTRUCTION_KIND.get(type(ins))
            if kind is None:
                kind = next((cls for cls in _INSTRUCTION_CLASSES if isinstance(ins, cls)), None)
            if kind is Label:
                labels[ins.name] = i
            body.append((kind, ins))
        body_len = len(body)
        pc = 0
        saved_sp = self.sp
        # The allocas allocated during this call: pc → address.
        #
        # The key is "this call": it lives in a local variable of _run, so every call gets its own copy and the
        # recursion levels do not interfere; and within one call, the 500th iteration of a loop reaching the same
        # alloca gets the same address as the 1st.
        #
        # This is not laziness — the backend does exactly this (the frame is subtracted once in the prologue).
        # If sp were decremented every time here, an alloca in a loop would eat the stack until it crashed, while
        # the same IR on bare metal is perfectly fine. The two implementations must give the same answer.
        frame_allocas: dict[int, int] = {}

        try:
            while True:
                if pc >= body_len:
                    raise IRRuntimeError(f"Function {f.name} reached the end without ret")
                kind, ins = body[pc]

                if kind is Label:
                    pc += 1
                elif kind is Const:
                    temps[ins.dst] = i64(ins.value)
                    pc += 1
                elif kind is Copy:
                    temps[ins.dst] = self._get(ins.src, env)
                    pc += 1
                elif kind is Binop:
                    temps[ins.dst] = apply_binop(
                        ins.op, self._get(ins.a, env), self._get(ins.b, env))
                    pc += 1
                elif kind is Load:
                    temps[ins.dst] = self.mem.load(
                        self._get(ins.base, env), ins.offset, ins.width)
                    pc += 1
                elif kind is Store:
                    self.mem.store(self._get(ins.base, env), ins.offset,
                                   self._get(ins.src, env), ins.width)
                    pc += 1
                elif kind is Alloca:
                    addr = frame_allocas.get(pc)
                    if addr is None:
                        # 16-byte alignment: the structs and the stack slots require it; once wrong, unfindable
                        sp = (self.sp - ins.size) & ~15
                        if sp < self.mem_top:
                            raise IRRuntimeError(
                                f"alloca({ins.size}) ran the stack into the data segment (sp=0x{sp:x})")
                        self.sp = sp
                        addr = sp
                        frame_allocas[pc] = addr
                    temps[ins.dst] = addr
                    pc += 1
                elif kind is Global:
                    try:
                        temps[ins.dst] = self.globals[ins.name]
                    except KeyError:
                        raise IRRuntimeError(f"Undefined data symbol {ins.name}") from None
                    pc += 1
                elif kind is Jump:
                    pc = self._label(labels, ins.target)
                elif kind is Branch:
                    pc = self._label(labels,
                                     ins.then_ if self._get(ins.cond, env) else ins.else_)
                elif kind is Call:
                    argv = [self._get(a, env) for a in ins.args]
                    r = self.call(ins.fn, argv)
                    if ins.dst is not None:
                        temps[ins.dst] = r
                    pc += 1
                elif kind is Syscall:
                    fn = self.syscalls.get(ins.name)
                    if fn is None:
                        # model.parse already rejects unknown names; this is only the last assertion.
                        # The wording matches the IR validation and the backend: the whitelist is a closed set.
                        raise IRRuntimeError(
                            f"unknown syscall {ins.name!r}"
                            f"(only allowed: {', '.join(SYS_NAMES)})")
                    argv = [self._get(a, env) for a in ins.args]
                    r = fn(*argv)
                    if ins.dst is not None:
                        temps[ins.dst] = i64(r)
                    pc += 1
                elif kind is Ret:
                    return self._get(ins.value, env) if ins.value is not None else 0
                else:
                    raise IRRuntimeError(f"Unknown instruction: {type(ins).__name__}")
        finally:
            self.sp = saved_sp

    def _get(self, v: Val, env) -> int:
        if v.kind == "imm":
            return i64(v.n)
        try:
            return env[0 if v.kind == "tmp" else 1][v.n]
        except KeyError:
            raise IRRuntimeError(f"read of unassigned {v}") from None

    @staticmethod
    def _label(labels: dict, name: str) -> int:
        try:
            return labels[name]
        except KeyError:
            raise IRRuntimeError(f"Undefined label: {name}") from None


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("Usage: interp.py <file.ir> [integer arguments...]", file=sys.stderr)
        return 2

    path = Path(argv[1])
    try:
        args = [int(x, 0) for x in argv[2:]]
    except ValueError:
        print(f"argument must be an integer: {argv[2:]}", file=sys.stderr)
        return 2

    try:
        from ir.model import parse
        mod = parse(path.read_text(encoding="utf-8"))
    except OSError as e:
        print(f"cannot read {path}: {e}", file=sys.stderr)
        return 2
    except Exception as e:
        print(f"{path}: {e}", file=sys.stderr)
        return 1

    if "main" not in mod.funcs:
        print(f"{path}: no main function, cannot run as a program", file=sys.stderr)
        return 2

    try:
        r = Interp(mod).call("main", args)
    except ExitRequest as e:
        sys.stdout.flush()
        return e.code
    except IRRuntimeError as e:
        print(f"Runtime error: {e}", file=sys.stderr)
        return 1

    sys.stdout.flush()
    # The return value of main is the **process exit code**, consistent with the backend's _start (rdi = rax → exit).
    # This used to be print(r): so "the interpreter's stdout" was the program output plus one extra number, while
    # the machine code's stdout holds only the program output. The two implementations define the output
    # differently, so the differential comparison rests on "the test script knows which channel to look at".
    return r & 0xFF


if __name__ == "__main__":
    sys.exit(main(sys.argv))
