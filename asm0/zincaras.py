#!/usr/bin/env python3
"""zincaras -- the zincar assembler (track B implementation)

Usage:  zincaras input.cas -o output [--target=linux-x86_64|macos-x86_64|macos-aarch64|windows-x86_64]

Design constraints (S1 stage):
  - single PT_LOAD segment, R+X, fixed base 0x400000
  - layout = [ELF header 120 bytes][.text][.data]
  - two-pass scan: the first pass fixes the label addresses, the second emits the bytes
  - every jump uses rel32 and every immediate involving a label uses 32 bits -- the length is
    independent of the label value, so the first pass can compute addresses exactly

Supported instructions (the 30 of S1):
  mov  lea  add  sub  and  or  xor  cmp  test
  imul idiv div neg  not  inc  dec  shl  shr  sar
  jmp  je jne jl jle jg jge  call ret  push pop  syscall
"""

import sys
import os
import struct
import hashlib
import subprocess

# The PE writer is a sibling module. Keep the import local to the script directory so
# running asm0/zincaras.py directly and importing it both work.
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from pe import build_pe, IMAGE_BASE as PE_BASE, TEXT_RVA as PE_TEXT_RVA

BASE = 0x400000
HDR = 120                      # ELF64 header 64 + one program header 56

# How many bytes the Mach-O header and load commands take decides where .text starts -- the assembler must
# know it before the first scan, because text_base = BASE + HDR (the whole premise of the two-pass
# scan is "the length is independent of the label value", so a changed header length must change in step).
#
#   mach_header_64        32   magic cputype cpusubtype filetype ncmds sizeofcmds flags reserved
#   LC_SEGMENT_64 __TEXT  72   cmd cmdsize segname vmaddr vmsize fileoff filesize maxprot initprot nsects flags
#   LC_SEGMENT_64 __LINKEDIT 72
#   LC_UNIXTHREAD        184   cmd cmdsize(8) + flavor(4) + count(4) + x86_THREAD_STATE64(168)
#   LC_CODE_SIGNATURE     16   cmd cmdsize dataoff datasize
#
# These numbers are fixed by the format, they are not a choice -- leave out one field and the kernel rejects it.
MACHO_HDR = 32 + 72 + 72 + 72 + 184 + 16

# The layout of those 168 bytes inside LC_UNIXTHREAD (x86_THREAD_STATE64):
#   flavor = 4 (x86_THREAD_STATE64), count = 42 (21 uint64 / 4)
#   rax rbx rcx rdx rdi rsi rbp rsp r8 r9 r10 r11 r12 r13 r14 r15 rip rflags cs fs gs
# rip is the 17th field (the 16th counting from 0).
MACHO_TS_COUNT = 42
MACHO_RIP_INDEX = 16

R64 = {
    'rax': 0, 'rcx': 1, 'rdx': 2, 'rbx': 3,
    'rsp': 4, 'rbp': 5, 'rsi': 6, 'rdi': 7,
}
for _i in range(8, 16):
    R64[f'r{_i}'] = _i

R32 = {
    'eax': 0, 'ecx': 1, 'edx': 2, 'ebx': 3,
    'esp': 4, 'ebp': 5, 'esi': 6, 'edi': 7,
}
for _i in range(8, 16):
    R32[f'r{_i}d'] = _i

# Only the low 8 8-bit registers are known: enough for the backend to produce comparison results
# and byte extensions, and it sidesteps the whole pile of historical baggage where al/ah conflict with REX prefixes.
R8 = {
    'al': 0, 'cl': 1, 'dl': 2, 'bl': 3,
    'spl': 4, 'bpl': 5, 'sil': 6, 'dil': 7,
}

# The encoding of setcc = the encoding of the matching jcc + 0x10
SETCC = {
    'sete': 0x94, 'setne': 0x95,
    'setl': 0x9C, 'setle': 0x9E, 'setg': 0x9F, 'setge': 0x9D,
    'setb': 0x92, 'setbe': 0x96, 'seta': 0x97, 'setae': 0x93,
}


class AsmError(Exception):
    pass


# ---------------------------------------------------------------- encoding helpers

def rex(w=0, r=0, x=0, b=0):
    v = 0x40 | (w << 3) | (r << 2) | (x << 1) | b
    return b'' if v == 0x40 else bytes([v])


def modrm(mod, reg, rm):
    return bytes([(mod << 6) | ((reg & 7) << 3) | (rm & 7)])


def imm32(v):
    """32-bit immediate / rel32 displacement, truncated to 32 bits in two's complement.

    **Truncation is mandatory, not a plain pack**: a rel32 is a relative displacement, semantically modulo 2³².
    During the first scan (text_size) the symbol table is still empty and undefined symbols count as 0, so
    the displacement of `call main` is `0 - (ip + 5)` -- with the load base 0x400000 it is
    -4194429, which just happens to land inside int32; with the Mach-O base 0x100000000 it becomes
    -4294967429, a plain struct.error.

    "Accidentally works under the old base" is luck: the displacement computed at that moment is not
    the true value, it merely did not overflow. Truncating in two's complement is right -- the true value
    (second pass, complete symbol table) is always a small displacement and truncation leaves it alone; the
    fake displacement of the first pass does not affect the **length** whatever it is, and a length independent of the label value is the premise of the two-pass scan.
    """
    return struct.pack('<I', v & 0xFFFFFFFF)


def _is_literal(tok: str) -> bool:
    """Is this operand a numeric literal (rather than a symbol reference)?

    It decides which encoding `mov reg, imm` takes: a literal may pick a short encoding by size,
    a symbol must always use 64 bits -- otherwise the instruction length would depend on the value of the symbol, and the two-pass scan would no longer hold.
    """
    try:
        int(tok.strip(), 0)
        return True
    except ValueError:
        return False


def encode_mem(disp, base, reg_field, w, opcode):
    """Memory operand -> REX + opcode + ModRM + (SIB) + disp

    REX must be generated uniformly here: W comes from the operand width, B from the base register,
    R from reg_field. If a caller assembles its own 0x48 on top, that becomes a double REX -- the instruction shifts.
    """
    b = base & 7
    if disp == 0 and b != 5:                 # [rax]
        body = modrm(0, reg_field, b)
        tail = b''
    elif -128 <= disp <= 127:                # [rax+8] / [rbp+0] must also go through mod=01
        body = modrm(1, reg_field, b)
        tail = bytes([disp & 0xFF])
    else:                                    # [rax+0x1234]
        body = modrm(2, reg_field, b)
        tail = imm32(disp)
    if b == 4:                               # rsp/r12 must carry a SIB
        body += bytes([0x24])
    return rex(w=w, r=(reg_field >> 3) & 1, b=(base >> 3) & 1) + opcode + body + tail


# ---------------------------------------------------------------- statement parsing

class Stmt:
    __slots__ = ('kind', 'a', 'b', 'line')

    def __init__(self, kind, a=None, b=None, line=0):
        self.kind, self.a, self.b, self.line = kind, a, b, line


def split_operands(s, keep_empty=False):
    """Split on commas, ignoring the ones inside [] and inside """""
    out, cur, depth, instr = [], '', 0, False
    for ch in s:
        if ch == '"':
            instr = not instr
        elif not instr and ch == '[':
            depth += 1
        elif not instr and ch == ']':
            depth -= 1
        if ch == ',' and depth == 0 and not instr:
            out.append(cur.strip())
            cur = ''
        else:
            cur += ch
    if cur.strip() or (keep_empty and out):
        out.append(cur.strip())
    return out


def unescape(s):
    out, i = bytearray(), 0
    while i < len(s):
        c = s[i]
        if c != '\\':
            out.extend(c.encode())
            i += 1
            continue
        i += 1
        e = s[i]
        if e == 'n':
            out.append(10)
        elif e == 't':
            out.append(9)
        elif e == 'r':
            out.append(13)
        elif e == '0':
            out.append(0)
        elif e == '\\':
            out.append(92)
        elif e == '"':
            out.append(34)
        elif e == 'x':
            out.append(int(s[i + 1:i + 3], 16))
            i += 2
        else:
            raise AsmError(f'unknown escape \\{e}')
        i += 1
    return bytes(out)


def strip_comment(line: str) -> str:
    """Strip the `;` comment -- but recognise a `;` inside quotes.

    This used to be `line.split(';', 1)[0]`. It looked good enough, until a string
    literal happened to be ";" (the lexer prints the semicolon when it reports an error): the whole line was
    cut in half into `.ascii "`, and `'"'` both "starts with a quote" and "ends with a quote", so the check
    passed, the unescaping produced an empty string, that string **silently disappeared** from the data
    section, and every label after it shifted. No error, no crash -- every string simply pointed at someone else's content.

    A bug like this can only be found by actually using it: nobody thinks of ";" as data while writing an assembler.
    """
    out = []
    i = 0
    in_str = False
    while i < len(line):
        c = line[i]
        if in_str and c == '\\':
            out.append(c)
            i += 1
            if i < len(line):
                out.append(line[i])
                i += 1
            continue
        if c == '"':
            in_str = not in_str
        elif c == ';' and not in_str:
            break
        out.append(c)
        i += 1
    return ''.join(out)


def imports_of(stmts):
    """Collect .import <dll> <name> directives in source order.

    Returns [(dll, [name, ...]), ...] with each name once. The PE import directory needs a
    stable order; a Python dict keeps insertion order on every supported interpreter.
    """
    by_dll = {}
    for st in stmts:
        if st.kind != 'dir' or st.a != '.import':
            continue
        parts = st.b.split()
        if len(parts) != 2:
            raise AsmError(f'line {st.line}: .import requires <dll> <function>')
        dll, name = parts
        names = by_dll.setdefault(dll, [])
        if name not in names:
            names.append(name)
    return list(by_dll.items())


def imul_literal(token, lineno):
    """Read an ASCII signed-32 literal, never a pass-dependent symbol."""
    text = token.strip()
    neg = text.startswith('-')
    if text.startswith(('-', '+')):
        text = text[1:]
    prefix = text[:2].lower() if text.startswith('0') else ''
    alphabet = {'0b': '01', '0o': '01234567', '0x': '0123456789abcdefABCDEF'}.get(prefix)
    if alphabet is None:
        alphabet, base = '0123456789', 10
    else:
        base, text = {'0b': 2, '0o': 8, '0x': 16}[prefix], text[2:]
    if not text or any(c not in alphabet for c in text):
        raise AsmError(f'line {lineno}: imul immediate must be an integer literal')
    text = text.lstrip('0')
    if len(text) > 32:
        raise AsmError(f'line {lineno}: imul immediate out of signed 32-bit range')
    value = int(text or '0', base)
    if value > 2147483647 + neg:
        raise AsmError(f'line {lineno}: imul immediate out of signed 32-bit range')
    return -value if neg else value


def parse(path):
    """Cut the source file into a sequence of Stmt. A section switch uses kind='seg'"""
    stmts = []
    seg = 'text'
    for lineno, raw in enumerate(open(path, encoding='utf-8'), 1):
        line = strip_comment(raw).strip()
        if not line:
            continue

        # label
        if line.endswith(':') and ' ' not in line:
            stmts.append(Stmt('label', line[:-1], seg, lineno))
            continue
        if ':' in line and not line.startswith('.'):
            head, rest = line.split(':', 1)
            if head and ' ' not in head:
                stmts.append(Stmt('label', head, seg, lineno))
                line = rest.strip()
                if not line:
                    continue

        # pseudo-instruction
        if line.startswith('.'):
            parts = line.split(None, 1)
            op = parts[0].lower()
            arg = parts[1] if len(parts) > 1 else ''
            if op == '.text':
                seg = 'text'
                stmts.append(Stmt('seg', 'text', None, lineno))
            elif op == '.data':
                seg = 'data'
                stmts.append(Stmt('seg', 'data', None, lineno))
            else:
                stmts.append(Stmt('dir', op, arg, lineno))
            continue

        parts = line.split(None, 1)
        mnem = parts[0].lower()
        ops = split_operands(parts[1], keep_empty=(mnem == 'imul')) if len(parts) > 1 else []
        stmts.append(Stmt('ins', mnem, ops, lineno))
    return stmts


# ---------------------------------------------------------------- assembler

class Assembler:
    def __init__(self):
        self.labels = {}
        self.text_base = BASE + HDR
        self.data_base = 0
        self.errors = []
        # PE-only bookkeeping. Empty and unused for ELF/Mach-O, so those outputs keep
        # their byte-for-byte shape.
        self.pe = False
        self.iat_calls = []          # (offset in .text, import name)
        self.abs64 = []              # offsets of 8-byte absolute label immediates in .text

    # --- operands ---

    def resolve(self, tok, lineno, strict):
        """Immediate / label -> integer"""
        t = tok.strip()
        if t in self.labels:
            return self.labels[t]
        try:
            return int(t, 0)
        except ValueError:
            if strict:
                raise AsmError(f'line {lineno}: undefined symbol {t!r}')
            return 0

    def operand(self, tok, lineno, strict):
        t = tok.strip()
        if t in R64:
            return ('reg', R64[t], 64)
        if t in R32:
            return ('reg', R32[t], 32)
        if t in R8:
            return ('reg', R8[t], 8)
        if t.startswith('[') and t.endswith(']'):
            inner = t[1:-1].strip()
            sign = +1
            for op in ('+', '-'):
                if op in inner:
                    base, rest = inner.split(op, 1)
                    sign = 1 if op == '+' else -1
                    base = base.strip()
                    d = self.resolve(rest.strip(), lineno, strict) * sign
                    if base not in R64:
                        raise AsmError(f'line {lineno}: base address must be a 64-bit register')
                    return ('mem', R64[base], d)
            if inner in R64:
                return ('mem', R64[inner], 0)
            raise AsmError(f'line {lineno}: cannot parse memory operand {t!r}')
        return ('imm', self.resolve(t, lineno, strict))

    # --- single instruction ---

    def emit_ins(self, kind, ops, lineno, strict, ip):
        def need(n):
            if len(ops) != n:
                raise AsmError(f'line {lineno}: {kind} requires {n} operands')

        if kind == 'syscall':
            return b'\x0f\x05'
        if kind == 'ret':
            return b'\xc3'
        if kind == 'cqo':
            return b'\x48\x99'

        if kind in ('push', 'pop'):
            need(1)
            o = self.operand(ops[0], lineno, strict)
            if o[0] != 'reg' or o[2] != 64:
                raise AsmError(f'line {lineno}: {kind} only supports 64-bit registers')
            n = o[1]
            op = 0x50 if kind == 'push' else 0x58
            return rex(b=(n >> 3) & 1) + bytes([op + (n & 7)])

        if kind == 'jmp' or kind in ('je', 'jne', 'jl', 'jle', 'jg', 'jge'):
            need(1)
            target = self.resolve(ops[0], lineno, strict)
            if kind == 'jmp':
                return b'\xe9' + imm32(target - (ip + 5))
            cc = {'je': 0x84, 'jne': 0x85, 'jl': 0x8C,
                  'jle': 0x8E, 'jg': 0x8F, 'jge': 0x8D}[kind]
            return b'\x0f' + bytes([cc]) + imm32(target - (ip + 6))

        if kind == 'call':
            need(1)
            return b'\xe8' + imm32(self.resolve(ops[0], lineno, strict) - (ip + 5))

        if kind == 'callimp':
            # PE only: FF 15 disp32 = call qword ptr [rip+disp32]. The displacement is patched
            # by build_pe once the IAT slot RVA is known; the instruction length never changes.
            need(1)
            if not self.pe:
                raise AsmError(f'line {lineno}: callimp is only available for --target=windows-x86_64')
            name = ops[0].strip()
            if not name:
                raise AsmError(f'line {lineno}: callimp requires an import name')
            if strict:
                self.iat_calls.append((ip - self.text_base, name))
            return b'\xff\x15\x00\x00\x00\x00'

        if kind == 'mov':
            need(2)
            d = self.operand(ops[0], lineno, strict)
            s = self.operand(ops[1], lineno, strict)

            # mov reg, imm
            if d[0] == 'reg' and s[0] == 'imm':
                n, bits = d[1], d[2]
                if bits == 32:
                    # r8d..r15d need REX.B, otherwise they would be encoded as eax..edi
                    return rex(b=(n >> 3) & 1) + bytes([0xB8 + (n & 7)]) + \
                        struct.pack('<I', s[1] & 0xFFFFFFFF)
                v = s[1]
                # **Symbols always use the 64-bit encoding (movabs)**; only literals pick by size.
                #
                # The whole premise of the two-pass scan is "the instruction length is independent of the
                # label value". Picking the encoding by the size of the immediate breaks it: in the first pass the
                # symbol table is empty and undefined symbols count as 0, so `mov rax, .msg` takes the
                # 32-bit immediate form (c7, 7 bytes); in the second pass the symbol table is complete and
                # .msg = 0x100000000+... exceeds int32, so it takes B8 (10 bytes). The lengths differ by 3
                # bytes, so the segment length is unstable -- with the load base 0x400000 it does not show up, merely because all the labels land inside int32 and the two passes **by luck** took the same path.
                is_sym = ops[1].strip() in self.labels or not _is_literal(ops[1])
                if not is_sym and -2**31 <= v < 2**31:
                    return rex(w=1, b=(n >> 3) & 1) + b'\xc7' + \
                        modrm(3, 0, n) + imm32(v)
                if self.pe and strict and is_sym and bits == 64:
                    # B8+rd is 2 bytes (REX.W + opcode), then the 8-byte absolute value.
                    # PE must record it as IMAGE_REL_BASED_DIR64 so a moved image still works.
                    self.abs64.append(ip - self.text_base + 2)
                return rex(w=1, b=(n >> 3) & 1) + bytes([0xB8 + (n & 7)]) + \
                    struct.pack('<q', v)

            # mov reg, reg
            if d[0] == 'reg' and s[0] == 'reg':
                n1, b1 = d[1], d[2]
                n2, b2 = s[1], s[2]
                if b1 != b2:
                    raise AsmError(f'line {lineno}: inconsistent register widths')
                return rex(w=(b1 == 64), r=(n2 >> 3) & 1, b=(n1 >> 3) & 1) + \
                    b'\x89' + modrm(3, n2, n1)

            # mov reg, [mem]
            if d[0] == 'reg' and s[0] == 'mem':
                n, bits = d[1], d[2]
                return encode_mem(s[2], s[1], n, 1 if bits == 64 else 0,
                                  b'\x8b' if bits != 8 else b'\x8a')
            # mov [mem], reg
            if d[0] == 'mem' and s[0] == 'reg':
                # An 8-bit write must be 88 /r (MOV r/m8, r8); 89 only covers 32/64 bits.
                # Getting this one wrong does not crash, it silently corrupts the neighbouring bytes -- so it must be right.
                return encode_mem(d[2], d[1], s[1],
                                  1 if s[2] == 64 else 0,
                                  b'\x89' if s[2] != 8 else b'\x88')
            # mov [mem], imm32
            if d[0] == 'mem' and s[0] == 'imm':
                return encode_mem(d[2], d[1], 0, 1, b'\xc7') + imm32(s[1])
            raise AsmError(f'line {lineno}: unsupported mov combination')

        if kind == 'movzx':
            need(2)
            d = self.operand(ops[0], lineno, strict)
            # `movzx rax, byte [rcx]` -- the byte/qword prefix is only accepted here;
            # it is not real syntax, just a marker for "read this width into 64 bits".
            src_tok = ops[1].strip()
            for pfx in ('byte ', 'BYTE '):
                if src_tok.startswith(pfx):
                    src_tok = src_tok[len(pfx):].strip()
            s = self.operand(src_tok, lineno, strict)
            if d[0] != 'reg' or d[2] != 64:
                raise AsmError(f'line {lineno}: movzx target must be a 64-bit register')
            if s[0] == 'mem':
                return encode_mem(s[2], s[1], d[1], 1, b'\x0f\xb6')
            if s[0] != 'reg' or s[2] != 8:
                raise AsmError(f'line {lineno}: movzx source must be an 8-bit register or byte memory')
            return rex(w=1, r=(d[1] >> 3) & 1, b=(s[1] >> 3) & 1) + \
                b'\x0f\xb6' + modrm(3, d[1], s[1])

        if kind in SETCC:
            need(1)
            o = self.operand(ops[0], lineno, strict)
            if o[0] != 'reg' or o[2] != 8:
                raise AsmError(f'line {lineno}: {kind} requires an 8-bit register (al..dil)')
            return b'\x0f' + bytes([SETCC[kind]]) + modrm(3, 0, o[1])

        if kind == 'lea':
            need(2)
            d = self.operand(ops[0], lineno, strict)
            s = self.operand(ops[1], lineno, strict)
            if d[0] != 'reg' or s[0] != 'mem':
                raise AsmError(f'line {lineno}: lea requires reg, [mem]')
            return encode_mem(s[2], s[1], d[1],
                              1 if d[2] == 64 else 0, b'\x8d')

        if kind in ('add', 'sub', 'and', 'or', 'xor', 'cmp', 'test'):
            need(2)
            d = self.operand(ops[0], lineno, strict)
            s = self.operand(ops[1], lineno, strict)
            if d[0] != 'reg':
                raise AsmError(f'line {lineno}: {kind} target must be a register')
            w = 1 if d[2] == 64 else 0

            if s[0] == 'reg':
                if s[2] != d[2]:
                    raise AsmError(f'line {lineno}: inconsistent register widths')
                opc = {'add': 0x01, 'sub': 0x29, 'and': 0x21, 'or': 0x09,
                       'xor': 0x31, 'cmp': 0x39, 'test': 0x85}[kind]
                return rex(w=w, r=(s[1] >> 3) & 1, b=(d[1] >> 3) & 1) + \
                    bytes([opc]) + modrm(3, s[1], d[1])

            if s[0] == 'imm':
                ext = {'add': 0, 'or': 1, 'and': 4, 'sub': 5,
                       'xor': 6, 'cmp': 7}.get(kind)
                if ext is None:
                    raise AsmError(f'line {lineno}: test does not support immediates')
                v = s[1]
                if -128 <= v <= 127:
                    return rex(w=w, b=(d[1] >> 3) & 1) + b'\x83' + \
                        modrm(3, ext, d[1]) + bytes([v & 0xFF])
                return rex(w=w, b=(d[1] >> 3) & 1) + b'\x81' + \
                    modrm(3, ext, d[1]) + imm32(v)
            raise AsmError(f'line {lineno}: unsupported {kind} operand')

        if kind == 'imul':
            if any(not op for op in ops):
                raise AsmError(f'line {lineno}: imul operand is empty')
            if len(ops) not in (2, 3):
                raise AsmError(f'line {lineno}: imul requires 2 or 3 operands')
            d = self.operand(ops[0], lineno, strict)
            s = self.operand(ops[1], lineno, strict)
            if d[0] != 'reg' or s[0] != 'reg' or d[2] != 64 or (len(ops) == 3 and s[2] != 64):
                raise AsmError(f'line {lineno}: imul requires reg64, reg64')
            prefix = rex(w=1, r=(d[1] >> 3) & 1, b=(s[1] >> 3) & 1)
            regs = modrm(3, d[1], s[1])
            if len(ops) == 2:
                return prefix + b'\x0f\xaf' + regs
            imm = imul_literal(ops[2], lineno)
            if -128 <= imm <= 127:
                return prefix + b'\x6b' + regs + bytes([imm & 0xff])
            return prefix + b'\x69' + regs + imm32(imm)

        if kind in ('idiv', 'div', 'neg', 'not', 'inc', 'dec'):
            need(1)
            o = self.operand(ops[0], lineno, strict)
            if o[0] != 'reg' or o[2] != 64:
                raise AsmError(f'line {lineno}: {kind} requires a 64-bit register')
            n = o[1]
            ext = {'neg': 3, 'not': 2, 'idiv': 7, 'div': 6,
                   'inc': 0, 'dec': 1}[kind]
            opc = b'\xf7' if kind in ('neg', 'not', 'idiv', 'div') else b'\xff'
            return rex(w=1, b=(n >> 3) & 1) + opc + modrm(3, ext, n)

        if kind in ('shl', 'shr', 'sar'):
            need(2)
            d = self.operand(ops[0], lineno, strict)
            s = self.operand(ops[1], lineno, strict)
            if d[0] != 'reg' or d[2] != 64:
                raise AsmError(f'line {lineno}: {kind} target must be a 64-bit register')
            ext = {'shl': 4, 'shr': 5, 'sar': 7}[kind]
            if s[0] == 'imm':
                return rex(w=1, b=(d[1] >> 3) & 1) + b'\xc1' + \
                    modrm(3, ext, d[1]) + bytes([s[1] & 0xFF])
            if s[0] == 'reg' and s[2] == 8 and s[1] == R8['cl']:
                return rex(w=1, b=(d[1] >> 3) & 1) + b'\xd3' + \
                    modrm(3, ext, d[1])
            raise AsmError(f'line {lineno}: {kind} requires imm8 or cl')

        raise AsmError(f'line {lineno}: unknown instruction {kind!r}')

    # --- pseudo-instructions ---

    def emit_dir(self, op, arg, lineno, strict):
        if op == '.ascii':
            # The length must be checked too: with a single `"` both startswith and endswith hold,
            # so `.ascii "` would be accepted as an empty string -- the accomplice of the bug above.
            if len(arg) < 2 or not (arg.startswith('"') and arg.endswith('"')):
                raise AsmError(f'line {lineno}: .ascii requires a string')
            return unescape(arg[1:-1])
        if op in ('.byte', '.long', '.quad'):
            fmt = {'.byte': '<b', '.long': '<i', '.quad': '<q'}[op]
            out = b''
            for tok in split_operands(arg):
                out += struct.pack(fmt, self.resolve(tok, lineno, strict))
            return out
        if op == '.zero':
            return b'\x00' * self.resolve(arg, lineno, strict)
        if op == '.import':
            if not self.pe:
                raise AsmError(f'line {lineno}: .import is only available for --target=windows-x86_64')
            return b''                       # metadata only; build_pe lays out the import table
        raise AsmError(f'line {lineno}: unknown pseudo-instruction {op}')

    # --- as a whole ---

    def _emit(self, st, strict, ip):
        if st.kind == 'ins':
            return self.emit_ins(st.a, st.b, st.line, strict, ip)
        return self.emit_dir(st.a, st.b, st.line, strict)

    def text_size(self, stmts):
        """Encode only .text, to determine the text length before data_base is known.
        Every instruction length is independent of the label value (jumps are always rel32), so this is exact."""
        n, seg = 0, 'text'
        for st in stmts:
            if st.kind == 'seg':
                seg = st.a
                continue
            if seg != 'text' or st.kind == 'label':
                continue
            n += len(self._emit(st, strict=False, ip=self.text_base + n))
        return n

    def assemble(self, stmts, record, strict):
        text, data = bytearray(), bytearray()
        off = {'text': 0, 'data': 0}
        seg = 'text'
        for st in stmts:
            if st.kind == 'seg':
                seg = st.a
                continue
            if st.kind == 'label':
                if record:
                    base = self.text_base if seg == 'text' else self.data_base
                    self.labels[st.a] = base + off[seg]
                continue
            base = self.text_base if seg == 'text' else self.data_base
            b = self._emit(st, strict, base + off[seg])
            (text if seg == 'text' else data).extend(b)
            off[seg] += len(b)
        return bytes(text), bytes(data)


# ---------------------------------------------------------------- ELF output

def build_elf(text, data):
    image = text + data
    total = HDR + len(image)
    e_ident = b'\x7fELF' + bytes([2, 1, 1, 0]) + b'\x00' * 8
    ehdr = struct.pack('<16sHHIQQQIHHHHHH',
                       e_ident, 2, 0x3E, 1,
                       BASE + HDR,      # e_entry
                       64,              # e_phoff
                       0, 0,            # e_shoff, e_flags
                       64, 56, 1, 0, 0, 0)
    phdr = struct.pack('<IIQQQQQQ',
                       1, 5,            # PT_LOAD, R|X
                       0, BASE, BASE,
                       total, total, 0x1000)
    assert len(ehdr) == 64 and len(phdr) == 56
    return ehdr + phdr + image


# ---------------------------------------------------------------- Mach-O output

#: The supported targets. The default is linux-x86_64, and the product is byte-identical to before it was written.
TARGETS = ('linux-x86_64', 'macos-x86_64', 'macos-aarch64', 'windows-x86_64')

MACHO_BASE = 0x100000000        # the conventional load base for a macOS executable
MACHO_PAGE = 0x1000             # the page size of x86-64 (on Apple Silicon it is 0x4000)


def build_macho(text, data):
    """Wrap .text/.data into a Mach-O x86-64 executable.

    Four places differ from ELF, each corresponding to a difference in how the kernel loads:

    1. **Entry**: ELF uses `e_entry` (an absolute virtual address). Mach-O does not use `LC_MAIN` --
        `load_main()` unconditionally sets `result->needs_dynlinker = TRUE`, and this file
        has no `LC_LOAD_DYLINKER`, so `if (result->needs_dynlinker && !dlp)
       ret = LOAD_FAILURE;` -> `EBADEXEC` -> `psignal_with_reason(SIGKILL)`.
        So the process never runs a single instruction. Instead it uses `LC_UNIXTHREAD`: the kernel reads
        `rip` straight from the thread state to build the thread, no dyld involved -- exactly the "syscall-only" design.
    2. **Segment table**: ELF's `PT_LOAD` only says "where and what permissions"; Mach-O's
        `LC_SEGMENT_64` also wants the segment name and `nsects`, and `vmsize` must be rounded to pages
        (`filesize` need not). There are two segments here: __TEXT holds code and data, __LINKEDIT
        holds the signature.
    3. **Signature**: on Apple Silicon `cs_process_global_enforcement()` is true,
        and without `LC_CODE_SIGNATURE` it is `LOAD_FAILURE`. So the ad-hoc signature has to be computed
        here -- once the bootstrap chain has to call `codesign`, it is no longer a bootstrap.
    4. **slide**: `if ((header->flags & MH_PIE) || is_dyld) slide = aslr_offset;`
        with flags = 0 the slide is always 0, so `rip` can be written as an absolute address directly.

    There is still only **one executable segment** (__TEXT), the data pages are R+X -- the same debt as on the ELF side:
    the data segment should be read-write and the code segment read-execute; separating them is S6's job when it writes a real section table.
    This keeps a single executable segment for now, because it affects correctness not at all, only exploitability.
    """
    image = text + data

    # codeLimit is the range the signature covers, and must be bytes that really exist in the file. It must be
    # page aligned -- the start of __LINKEDIT and codeLimit are both page aligned in ld64, and macOS 27
    # CoreTrust rejects an unaligned signature (Killed: 9, the log says CT signature
    # issue). Zero padding moves no label (the labels are all inside the image) and only adds zeros at
    # the tail of the file.
    code_limit = MACHO_HDR + len(image)
    image += b'\x00' * (-code_limit % MACHO_PAGE)
    code_limit += -code_limit % MACHO_PAGE

    nslots = (code_limit + MACHO_PAGE - 1) >> 12
    sig_size = signature_size(nslots)

    text_vmsize = (code_limit + MACHO_PAGE - 1) & ~(MACHO_PAGE - 1)
    link_vmsize = (sig_size + MACHO_PAGE - 1) & ~(MACHO_PAGE - 1)

    MH_MAGIC_64 = 0xFEEDFACF
    CPU_TYPE_X86_64 = 0x01000007
    CPU_SUBTYPE_ALL = 3
    MH_EXECUTE = 2
    LC_SEGMENT_64 = 0x19
    LC_UNIXTHREAD = 0x5
    LC_CODE_SIGNATURE = 0x1d
    NCMDS = 5
    SIZEOF_CMDS = 72 + 72 + 72 + 184 + 16

    hdr = struct.pack('<IiiIIIII',
                      MH_MAGIC_64, CPU_TYPE_X86_64, CPU_SUBTYPE_ALL,
                      MH_EXECUTE, NCMDS, SIZEOF_CMDS,
                      0, 0)            # flags, reserved
    # __PAGEZERO is not optional: AppleSystemPolicy on macOS 27 rejects an
    # x86-64 executable without it outright (Killed: 9, not a single instruction runs). vmsize
    # takes the base itself, leaving [0, MACHO_BASE) entirely empty, matching ld64's 64-bit product.
    seg_zero = struct.pack('<II16sQQQQIIII',
                           LC_SEGMENT_64, 72, b'__PAGEZERO',
                           0, MACHO_BASE,
                           0, 0,
                           0, 0,            # maxprot, initprot = none
                           0, 0)            # nsects, flags
    # initprot = 5 (r|x) and maxprot = 7 (rwx): __TEXT is code and the data is here too,
    # so it must be writable -- consistent with the R+X on the ELF side.
    seg_text = struct.pack('<II16sQQQQIIII',
                          LC_SEGMENT_64, 72, b'__TEXT',
                          MACHO_BASE, text_vmsize,
                          0,               # fileoff: the segment starts at the file header
                          code_limit,      # filesize
                          7, 5,            # maxprot, initprot
                          0, 0)            # nsects, flags
    # __LINKEDIT is read-only. It does not map the file header, so it takes no part in the kernel's
    # "there must be exactly one segment with fileoff == 0 and R|X" check (found_header_segment in mach_loader.c).
    seg_link = struct.pack('<II16sQQQQIIII',
                          LC_SEGMENT_64, 72, b'__LINKEDIT',
                          MACHO_BASE + text_vmsize, link_vmsize,
                          code_limit, sig_size,
                          1, 1,            # maxprot, initprot = r
                          0, 0)
    # x86_THREAD_STATE64: 21 uint64. cs is filled in by the kernel (`set_thread_state64` when
    # full == FALSE forces `saved_state->isf.cs = USER64_CS`); fs/gs stay 0.
    # rsp stays 0 -- `thread_userstack()` sees 0 and uses VM_USRSTACK64, and then
    # `exec_copyout_strings` + `thread_setuserstack` lay argc/argv down and
    # overwrite rsp. rflags stays 0, and the kernel does `(ts->rflags & ~EFL_USER_CLEAR) | EFL_USER_SET`.
    state = [0] * 21
    state[MACHO_RIP_INDEX] = MACHO_BASE + MACHO_HDR
    unixthread = struct.pack('<IIII', LC_UNIXTHREAD, 184, 4, MACHO_TS_COUNT) + \
        struct.pack('<21Q', *state)
    codesig = struct.pack('<IIII', LC_CODE_SIGNATURE, 16, code_limit, sig_size)

    assert len(hdr) == 32 and len(seg_zero) == 72
    assert len(seg_text) == 72 and len(seg_link) == 72
    assert len(unixthread) == 184 and len(codesig) == 16
    head = hdr + seg_zero + seg_text + seg_link + unixthread + codesig
    assert len(head) == MACHO_HDR, len(head)
    return head + image + build_signature(code_limit, nslots, head + image)


#: The CodeDirectory header length (version 0x20400, fields up to execSegFlags).
#: The kernel's `length < sizeof(*cd)` uses the **complete** structure (108 bytes, including
#: runtime/preEncryptOffset/linkage, the three fields added later), so the length must not
#: stop at the version's 88 -- the total length must be ≥ 108. 96 + 32×nslots is
#: 128 when nslots ≥ 1, which is enough.
CD_HDR = 88
CD_IDENT = b'zincar'
CD_HASH_OFFSET = 96          # roundup8(88 + len("zincar") + 1)
CS_SUPERBLOB_HDR = 12 + 8    # magic length count + one BlobIndex

CS_ADHOC = 0x2
CS_LINKER_SIGNED = 0x20000
CS_EXECSEG_MAIN_BINARY = 0x1
CSMAGIC_EMBEDDED_SIGNATURE = 0xFADE0CC0
CSMAGIC_CODEDIRECTORY = 0xFADE0C02
CSSLOT_CODEDIRECTORY = 0
CS_HASHTYPE_SHA256 = 2
CS_CD_VERSION = 0x20400


def signature_size(nslots):
    """The total signature length = SuperBlob header + CodeDirectory. It must be computable first:
    __LINKEDIT's filesize and LC_CODE_SIGNATURE's datasize both fall inside
    the range the hash must cover, and the circular dependence can only be broken this way."""
    return CS_SUPERBLOB_HDR + CD_HASH_OFFSET + 32 * nslots


def build_signature(code_limit, nslots, body):
    """The ad-hoc signature: a SuperBlob + a SHA-256 CodeDirectory.

    Every field is **big-endian** (ld64 has `#define bl htonl`) -- this is the easiest place to get wrong,
    and not one field of the whole signature structure is little-endian.

    The semantics of the page hash: `_cs_page_shift = 12`, page i covers
    `[i*4096, min((i+1)*4096, codeLimit))` -- **the last page hashes only the actual bytes**,
    not zero-padded to a full page (`cs_validate_hash` and `_libcd_read_page_mem` both cut at
    `image_size - pos`).
    """
    hashes = b''.join(
        hashlib.sha256(body[i * MACHO_PAGE:
                            min((i + 1) * MACHO_PAGE, code_limit)]).digest()
        for i in range(nslots))

    cd_len = CD_HASH_OFFSET + 32 * nslots
    # Packed in four parts rather than one '>13I4B4Q' -- that would push hashSize/hashType/
    # platform/pageSize, these four **single-byte** fields, into 32-bit integers; the total length would
    # still be 88, which the assert cannot catch, and only the kernel would reject.
    cd = struct.pack('>9I',
                     CSMAGIC_CODEDIRECTORY, cd_len, CS_CD_VERSION,
                     CS_ADHOC | CS_LINKER_SIGNED,
                     CD_HASH_OFFSET, CD_HDR, 0, nslots, code_limit)
    cd += struct.pack('>4B', 32, CS_HASHTYPE_SHA256, 0, 12)
    cd += struct.pack('>4I', 0, 0, 0, 0)          # spare2 scatter team spare3
    cd += struct.pack('>4Q', 0,                    # codeLimit64 = 0 -> use 32-bit
                      MACHO_BASE, code_limit, CS_EXECSEG_MAIN_BINARY)
    assert len(cd) == CD_HDR, len(cd)
    cd += CD_IDENT + b'\x00'
    cd += b'\x00' * (CD_HASH_OFFSET - len(cd))
    cd += hashes
    assert len(cd) == cd_len, (len(cd), cd_len)

    sb_len = CS_SUPERBLOB_HDR + cd_len
    # magic length count + one {type, offset} = 20 bytes
    sb = struct.pack('>IIIII',
                     CSMAGIC_EMBEDDED_SIGNATURE, sb_len, 1,
                     CSSLOT_CODEDIRECTORY, CS_SUPERBLOB_HDR)
    assert len(sb) == CS_SUPERBLOB_HDR, len(sb)
    return sb + cd


def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 1

    target = 'linux-x86_64'
    src = None
    dst = 'a.out'
    i = 1
    while i < len(argv):
        a = argv[i]
        if a.startswith('--target='):
            target = a.split('=', 1)[1]
            if target not in TARGETS:
                print(f'zincaras: unknown --target={target}'
                      f' (optional {" / ".join(TARGETS)})', file=sys.stderr)
                return 2
            i += 1
        elif a == '-o':
            if i + 1 >= len(argv):
                print('zincaras: -o requires a path', file=sys.stderr)
                return 2
            dst = argv[i + 1]
            i += 2
        elif src is None:
            src = a
            i += 1
        else:
            print(f'zincaras: extra argument {a!r}', file=sys.stderr)
            return 2
    if src is None:
        print(__doc__)
        return 1

    if target == 'macos-aarch64':
        # AArch64 has its own assembler; here we only forward the command line, so the unknown-target
        # diagnostic list stays the same as zincar-as's.
        arm = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'arm64asm.py')
        proc = subprocess.run([sys.executable, arm, src, '-o', dst])
        return proc.returncode

    # text_base must be fixed per target **before** the first scan: the whole premise of the two-pass
    # scan is "the instruction length is independent of the label value", and the header length is part of the label address, so it is fixed first.
    macho = target == 'macos-x86_64'
    pe = target == 'windows-x86_64'
    base = PE_BASE if pe else (MACHO_BASE if macho else BASE)
    hdr = PE_TEXT_RVA if pe else (MACHO_HDR if macho else HDR)

    stmts = parse(src)
    asm = Assembler()
    asm.pe = pe
    asm.text_base = base + hdr
    imports = imports_of(stmts) if pe else []

    # 1. Compute the .text length exactly first, which fixes the .data start
    text_len = asm.text_size(stmts)
    if pe:
        # .rdata starts on the next section-alignment boundary. The backend's data labels are
        # absolute VAs, so this must be decided before the label-recording pass.
        asm.data_base = base + PE_TEXT_RVA + ((text_len + 0xFFF) & ~0xFFF)
    else:
        asm.data_base = asm.text_base + text_len

    # 2. First pass: record every label (a symbol may be forward-referenced here, so a failed resolve counts as 0)
    asm.assemble(stmts, record=True, strict=False)

    # 3. Second pass: the symbol table is complete, emit the real machine code
    text, data = asm.assemble(stmts, record=False, strict=True)
    assert len(text) == text_len, f'unstable text length: {len(text)} != {text_len}'

    if pe:
        if '_start' not in asm.labels:
            raise AsmError('no _start label')
        entry_rva = asm.labels['_start'] - base
        rdata_rva = PE_TEXT_RVA + ((text_len + 0xFFF) & ~0xFFF)
        blob = build_pe(text, data, entry_rva, rdata_rva, imports,
                        asm.iat_calls, asm.abs64)
        kind = 'PE32+'
        entry = base + entry_rva
    else:
        blob = build_macho(text, data) if macho else build_elf(text, data)
        kind = 'Mach-O' if macho else 'ELF'
        entry = base + hdr
    with open(dst, 'wb') as f:
        f.write(blob)
    os.chmod(dst, 0o755)
    print(f'{dst}: {len(blob)} bytes  (.text {len(text)}  .data {len(data)}  '
          f'{kind}  entry 0x{entry:x})')
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv))
    except AsmError as e:
        print(f'zincaras: {e}', file=sys.stderr)
        sys.exit(1)
