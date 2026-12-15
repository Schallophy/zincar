#!/usr/bin/env python3
"""arm64asm -- the frozen AArch64 reference assembler / cold-boot bootstrap.

It supports only the forms `cc/back/aarch64.py` actually emits; it is not a general-purpose
assembler. The target file is a **dynamic Mach-O**: native arm64 on macOS 26/27 rejects a static
`LC_UNIXTHREAD` artifact (ASP SIGKILLs it outright), so it has to go through `LC_MAIN + dyld`.
This file generates `LC_LOAD_DYLINKER`, `LC_MAIN`, `LC_LOAD_DYLIB`, empty dyld metadata and an
ad-hoc signature itself, without calling clang.

**After the 2026-12 freeze**: the real assembler is the AArch64 path of `compiler/as.zcr`; this file
is kept as the reference implementation, the cold bootstrap and the input for rebaselining `seed/`; not extended further.

Every instruction is a fixed 4 bytes, so label addresses are computable in the first pass: the
encoding is a two-pass scan, but no length needs to be backfilled.

Usage: arm64asm.py input.s -o output
"""

from __future__ import annotations

import hashlib
import struct
import sys
from pathlib import Path

BASE = 0x100000000
PAGE = 0x4000                  # arm64 macOS: 16 KiB pages
HDR = 32 + 72 * 3 + 80 + 16 + 16 + 24 + 80 + 32 + 24 + 32 + 16 + 24 + 56 + 16 + 16 + 16

MH_MAGIC_64 = 0xFEEDFACF
CPU_TYPE_ARM64 = 0x0100000C
MH_EXECUTE = 2
MH_NOUNDEFS = 0x1
MH_DYLDLINK = 0x4
MH_TWOLEVEL = 0x80
MH_PIE = 0x200000

LC_SEGMENT_64 = 0x19
LC_SYMTAB = 0x2
LC_DYSYMTAB = 0xB
LC_LOAD_DYLINKER = 0x0E
LC_UUID = 0x1B
LC_BUILD_VERSION = 0x32
LC_SOURCE_VERSION = 0x2A
LC_MAIN = 0x80000028
LC_LOAD_DYLIB = 0x0C
LC_FUNCTION_STARTS = 0x26
LC_DATA_IN_CODE = 0x29
LC_DYLD_CHAINED_FIXUPS = 0x80000034
LC_DYLD_EXPORTS_TRIE = 0x80000033
LC_CODE_SIGNATURE = 0x1D

COND = {
    "eq": 0, "ne": 1, "cs": 2, "hs": 2, "cc": 3, "lo": 3,
    "mi": 4, "pl": 5, "vs": 6, "vc": 7, "hi": 8, "ls": 9,
    "ge": 10, "lt": 11, "gt": 12, "le": 13, "al": 14, "nv": 15,
}


class AsmError(Exception):
    pass


# ---------------------------------------------------------------- parsing helpers

def split_operands(s: str) -> list[str]:
    """Split the operands on top-level commas, keeping the ones inside [..] and inside quotes."""
    out, buf, depth, quote = [], [], 0, False
    for ch in s:
        if quote:
            buf.append(ch)
            if ch == '"' and (len(buf) < 2 or buf[-2] != "\\"):
                quote = False
            continue
        if ch == '"':
            quote = True
            buf.append(ch)
        elif ch == "[":
            depth += 1
            buf.append(ch)
        elif ch == "]":
            depth -= 1
            buf.append(ch)
        elif ch == "," and depth == 0:
            out.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
    if "".join(buf).strip():
        out.append("".join(buf).strip())
    return out


def reg(tok: str) -> tuple[int, int]:
    t = tok.strip()
    if t in ("sp", "xzr"):
        return 31, 64
    if t == "wzr":
        return 31, 32
    if t in ("fp", "x29"):
        return 29, 64
    if t in ("lr", "x30"):
        return 30, 64
    if len(t) >= 2 and t[0] in "xw" and t[1:].isdigit():
        n = int(t[1:])
        if not 0 <= n <= 30:
            raise AsmError(f"Register out of bounds: {tok}")
        return n, 64 if t[0] == "x" else 32
    raise AsmError(f"Unknown register: {tok}")


def imm(tok: str) -> int:
    t = tok.strip()
    if t.startswith("#"):
        t = t[1:].strip()
    try:
        return int(t, 0)
    except ValueError:
        raise AsmError(f"Unknown immediate: {tok}")


def mem(tok: str) -> tuple[int, int, int]:
    """[base] / [base, #off] -> (base_no, off, base_width)."""
    t = tok.strip()
    if not t.startswith("[") or "]" not in t:
        raise AsmError(f"Unrecognized memory operand: {tok}")
    inner = t[1:t.index("]")]
    parts = split_operands(inner)
    b, w = reg(parts[0])
    off = imm(parts[1]) if len(parts) > 1 else 0
    return b, off, w


def decode_ascii(s: str) -> bytes:
    """Turn the .ascii escapes back into bytes; only the kinds escape() can produce are recognized."""
    t = s.strip()
    if len(t) < 2 or t[0] != '"' or t[-1] != '"':
        raise AsmError(f"Unknown .ascii: {s}")
    body = t[1:-1]
    out = bytearray()
    i = 0
    while i < len(body):
        ch = body[i]
        if ch != "\\":
            out.append(ord(ch))
            i += 1
            continue
        i += 1
        if i >= len(body):
            raise AsmError("string ends with a backslash")
        e = body[i]
        i += 1
        if e == "n":
            out.append(10)
        elif e == "t":
            out.append(9)
        elif e == "r":
            out.append(13)
        elif e == "\\":
            out.append(92)
        elif e == '"':
            out.append(34)
        elif e == "x":
            out.append(int(body[i:i + 2], 16))
            i += 2
        else:
            raise AsmError(f"unknown escape: \\{e}")
    return bytes(out)


# ---------------------------------------------------------------- encoding

def enc_add_sub(mnemonic: str, ops: list[str]) -> int:
    rd, _ = reg(ops[0])
    rn, _ = reg(ops[1])
    if ops[2].strip().startswith("#"):
        val = imm(ops[2])
        if not 0 <= val <= 0xFFF:
            raise AsmError(f"{mnemonic} immediate out of range: {val}")
        base = 0x91000000 if mnemonic == "add" else 0xD1000000
        return base | (val << 10) | (rn << 5) | rd
    rm, _ = reg(ops[2])
    if rd == 31 or rn == 31:
        # SP is only legal in the extended-register form; a 31 in the shifted-register form is xzr.
        # Using the wrong form raises no error, it just becomes `neg xzr, x9` -- sp stays put.
        # option=3 (UXTX) is the default extension for 64-bit registers; dropping 0x6000 gives
        # another extension, and the value gets truncated or wrongly extended.
        base = 0x8B200000 if mnemonic == "add" else 0xCB200000
        base |= 3 << 13
    else:
        base = 0x8B000000 if mnemonic == "add" else 0xCB000000
    return base | (rm << 16) | (rn << 5) | rd


def enc_mov_imm(rd: int, val: int) -> int:
    if 0 <= val <= 0xFFFF:
        return 0xD2800000 | (val << 5) | rd
    if -0x10000 <= val < 0:
        return 0x92800000 | ((~val & 0xFFFF) << 5) | rd
    raise AsmError(f"mov immediate too large (backend should use movz/movk instead): {val}")


def enc_ldr_str(mnemonic: str, ops: list[str]) -> int:
    rt, width = reg(ops[0])
    rb, off, _ = mem(ops[1])
    if mnemonic in ("ldr", "str"):
        if off % 8:
            raise AsmError(f"{mnemonic} offset not aligned to 8: {off}")
        imm12 = off // 8
        base = 0xF9400000 if mnemonic == "ldr" else 0xF9000000
    else:
        imm12 = off
        base = 0x39400000 if mnemonic == "ldrb" else 0x39000000
    if rt == 31 and mnemonic == "ldr":
        # xzr as a destination is syntactically legal, but the backend never emits it; keeping the
        pass
    return base | (imm12 << 10) | (rb << 5) | rt


def enc_shift(mnemonic: str, ops: list[str]) -> int:
    rd, _ = reg(ops[0])
    rn, _ = reg(ops[1])
    rm, _ = reg(ops[2])
    base = {"lslv": 0x9AC02000, "lsrv": 0x9AC02400, "asrv": 0x9AC02800}[mnemonic]
    return base | (rm << 16) | (rn << 5) | rd


def enc_reg3(mnemonic: str, ops: list[str]) -> int:
    rd, _ = reg(ops[0])
    rn, _ = reg(ops[1])
    rm, _ = reg(ops[2])
    base = {"and": 0x8A000000, "orr": 0xAA000000, "eor": 0xCA000000,
            "mul": 0x9B007C00, "sdiv": 0x9AC00C00}[mnemonic]
    return base | (rm << 16) | (rn << 5) | rd


def enc_msub(ops: list[str]) -> int:
    rd, _ = reg(ops[0])
    rn, _ = reg(ops[1])
    rm, _ = reg(ops[2])
    ra, _ = reg(ops[3])
    return 0x9B008000 | (rm << 16) | (ra << 10) | (rn << 5) | rd


def enc_msub_alias(ops: list[str]) -> int:
    return enc_msub(ops)


def enc_csel(rd: int, rn: int, rm: int, cond: int, base: int) -> int:
    return base | (rm << 16) | (cond << 12) | (rn << 5) | rd


def encode(instr: str, pc: int, labels: dict[str, int]) -> int:
    parts = instr.strip().split(None, 1)
    m = parts[0].lower()
    ops = split_operands(parts[1]) if len(parts) > 1 else []

    if m == "add" and len(ops) == 3 and ops[2].strip().endswith("@PAGEOFF"):
        rd, _ = reg(ops[0])
        rn, _ = reg(ops[1])
        sym = ops[2].strip().split("@")[0]
        target = labels[sym]
        return 0x91000000 | ((target & 0xFFF) << 10) | (rn << 5) | rd

    if m in ("add", "sub"):
        return enc_add_sub(m, ops)

    if m == "mov":
        rd, _ = reg(ops[0])
        if ops[1].strip().startswith("#"):
            return enc_mov_imm(rd, imm(ops[1]))
        rn, _ = reg(ops[1])
        return 0x91000000 | (rn << 5) | rd

    if m in ("movz", "movk"):
        rd, _ = reg(ops[0])
        val = imm(ops[1])
        shift = 0
        if len(ops) > 2:
            shift = imm(ops[2].replace("lsl", "").strip())
        hw = shift // 16
        base = 0xD2800000 if m == "movz" else 0xF2800000
        return base | (hw << 21) | ((val & 0xFFFF) << 5) | rd

    if m in ("ldr", "str", "ldrb", "strb"):
        return enc_ldr_str(m, ops)

    if m == "stp":
        if ops[2].replace(" ", "") == "[sp,#-16]!" and reg(ops[0])[0] == 29 and reg(ops[1])[0] == 30:
            return 0xA9BF7BFD
        raise AsmError(f"unsupported stp: {instr}")

    if m == "ldp":
        if ops[2].replace(" ", "") == "[sp]" and imm(ops[3]) == 16 and reg(ops[0])[0] == 29 and reg(ops[1])[0] == 30:
            return 0xA8C17BFD
        raise AsmError(f"unsupported ldp: {instr}")

    if m == "cmp":
        rn, _ = reg(ops[0])
        rm, _ = reg(ops[1])
        return 0xEB000000 | (rm << 16) | (rn << 5) | 31

    if m == "cset":
        rd, _ = reg(ops[0])
        c = COND[ops[1].strip()]
        return enc_csel(rd, 31, 31, c ^ 1, 0x9A800400)

    if m == "cneg":
        rd, _ = reg(ops[0])
        rn, _ = reg(ops[1])
        c = COND[ops[2].strip()]
        return enc_csel(rd, rn, rn, c ^ 1, 0xDA800400)

    if m == "cbnz":
        rt, _ = reg(ops[0])
        target = labels[ops[1].strip()]
        off = (target - pc) // 4
        if off < -(1 << 18) or off >= (1 << 18):
            raise AsmError(f"cbnz out of range: {instr}")
        return 0xB5000000 | ((off & 0x7FFFF) << 5) | rt

    if m == "b":
        target = labels[ops[0].strip()]
        off = (target - pc) // 4
        if off < -(1 << 25) or off >= (1 << 25):
            raise AsmError(f"b out of range: {instr}")
        return 0x14000000 | (off & 0x3FFFFFF)

    if m == "bl":
        target = labels[ops[0].strip()]
        off = (target - pc) // 4
        if off < -(1 << 25) or off >= (1 << 25):
            raise AsmError(f"bl out of range: {instr}")
        return 0x94000000 | (off & 0x3FFFFFF)

    if m == "ret":
        return 0xD65F03C0

    if m == "svc":
        return 0xD4000001 | ((imm(ops[0]) & 0xFFFF) << 5)

    if m == "adrp":
        rd, _ = reg(ops[0])
        sym = ops[1].split("@")[0]
        target = labels[sym]
        imm21 = (target >> 12) - (pc >> 12)
        immlo = imm21 & 3
        immhi = (imm21 >> 2) & 0x7FFFF
        return 0x90000000 | (immlo << 29) | (immhi << 5) | rd

    if m == "msub":
        return enc_msub(ops)

    if m in ("lslv", "lsrv", "asrv"):
        return enc_shift(m, ops)

    if m in ("and", "orr", "eor", "mul", "sdiv"):
        return enc_reg3(m, ops)

    raise AsmError(f"unknown instruction: {instr}")


# ---------------------------------------------------------------- file

def parse(lines: list[str]):
    text_items = []       # ("insn", str) / ("label", name)
    data_items = []       # ("label", name) / ("bytes", b) / ("align", n)
    mode = "text"
    text_off = 0
    for line in lines:
        s = line.strip()
        if not s or s.startswith("//"):
            continue
        if s == ".text":
            mode = "text"
            continue
        if s == ".data":
            mode = "data"
            continue
        if s.startswith(".globl"):
            continue
        if s.startswith(".p2align"):
            if mode == "data":
                data_items.append(("align", 1 << int(s.split()[1], 0)))
            continue
        if s.startswith(".ascii"):
            if mode != "data":
                raise AsmError(".ascii is only supported in the data section")
            data_items.append(("bytes", decode_ascii(s[len(".ascii"):])))
            continue
        if s.endswith(":"):
            if mode == "data":
                data_items.append(("label", s[:-1]))
            else:
                text_items.append(("label", s[:-1]))
                text_items[-1] = ("label", s[:-1], text_off)
            continue
        if mode != "text":
            raise AsmError(f"instruction found in data section: {s}")
        text_items.append(("insn", s, text_off))
        text_off += 4
    return text_items, data_items, text_off


def build(lines: list[str]) -> bytes:
    text_items, data_items, code_len = parse(lines)

    # First pass: data layout and labels
    data = bytearray()
    labels: dict[str, int] = {}
    for item in data_items:
        if item[0] == "align":
            n = item[1]
            while len(data) % n:
                data.append(0)
        elif item[0] == "bytes":
            data += item[1]
        else:
            labels[item[1]] = BASE + HDR + code_len + len(data)

    # Second pass: text label addresses / entry point
    for item in text_items:
        if item[0] == "label":
            labels[item[1]] = BASE + HDR + item[2]
    if "_start" not in labels:
        raise AsmError("missing _start label")
    entry_off = labels["_start"] - (BASE + HDR)

    code = bytearray()
    pc = BASE + HDR
    for item in text_items:
        if item[0] == "label":
            continue
        word = encode(item[1], pc, labels)
        code += struct.pack("<I", word & 0xFFFFFFFF)
        pc += 4
    assert len(code) == code_len

    text_raw = bytes(code) + bytes(data)
    text_filesize = (HDR + len(text_raw) + PAGE - 1) & ~(PAGE - 1)
    text_padded = text_raw + b"\0" * (text_filesize - HDR - len(text_raw))

    # No bindings, but dyld still validates imports_format and one zero
    # seg_info_offset per segment (including __PAGEZERO and __LINKEDIT).
    # 32-byte padded header, starts[3], empty imports/symbols, 8-byte trie.
    meta = struct.pack("<9I28x", 0, 32, 52, 52, 0, 1, 0, 0, 3)
    sig_off = text_filesize + len(meta)
    nslots = (sig_off + PAGE - 1) // PAGE
    sig_size = 20 + 96 + 32 * nslots
    link_size = len(meta) + sig_size
    link_vmsize = (link_size + PAGE - 1) & ~(PAGE - 1)

    # The header and the load commands
    dylname = b"/usr/lib/dyld\0"
    dyl = struct.pack("<III", LC_LOAD_DYLINKER, 32, 12) + dylname + \
        b"\0" * (32 - 12 - len(dylname))
    libname = b"/usr/lib/libSystem.B.dylib\0"
    lib = struct.pack("<IIIIII", LC_LOAD_DYLIB, 56, 24, 2, 0x10000, 0x10000) + \
        libname + b"\0" * (56 - 24 - len(libname))
    uuid = struct.pack("<II16s", LC_UUID, 24, hashlib.sha256(text_raw).digest()[:16])
    buildver = struct.pack("<IIIIII", LC_BUILD_VERSION, 32, 1, 0x0F0000, 0x0F0000, 1) + \
        struct.pack("<II", 3, 27106)
    sourcever = struct.pack("<IIQ", LC_SOURCE_VERSION, 16, 0)
    chained = struct.pack("<IIII", LC_DYLD_CHAINED_FIXUPS, 16, text_filesize, 56)
    exports = struct.pack("<IIII", LC_DYLD_EXPORTS_TRIE, 16, text_filesize + 56, 8)
    symtab = struct.pack("<II", LC_SYMTAB, 24) + struct.pack("<IIII", 0, 0, 0, 0)
    dysymtab = struct.pack("<II", LC_DYSYMTAB, 80) + struct.pack("<18I", *([0] * 18))
    main = struct.pack("<IIQQ", LC_MAIN, 24, HDR + entry_off, 0)
    func = struct.pack("<IIII", LC_FUNCTION_STARTS, 16, sig_off, 0)
    data_in_code = struct.pack("<IIII", LC_DATA_IN_CODE, 16, sig_off, 0)
    code_sig = struct.pack("<IIII", LC_CODE_SIGNATURE, 16, sig_off, sig_size)

    cmds = [chained, exports, symtab, dysymtab, dyl, uuid, buildver, sourcever,
            main, lib, func, data_in_code, code_sig]
    sizeofcmds = 72 * 3 + 80 + sum(len(c) for c in cmds)
    assert 32 + sizeofcmds == HDR, (32 + sizeofcmds, HDR)

    flags = MH_NOUNDEFS | MH_DYLDLINK | MH_TWOLEVEL | MH_PIE
    hdr = struct.pack("<IiiIIIII", MH_MAGIC_64, CPU_TYPE_ARM64, 0, MH_EXECUTE,
                      3 + len(cmds), sizeofcmds, flags, 0)
    pz = struct.pack("<II16sQQQQIIII", LC_SEGMENT_64, 72, b"__PAGEZERO",
                     0, BASE, 0, 0, 0, 0, 0, 0)
    text = struct.pack("<II16sQQQQIIII", LC_SEGMENT_64, 152, b"__TEXT",
                       BASE, text_filesize, 0, text_filesize, 5, 5, 1, 0)
    text += struct.pack("<16s16sQQIIIIIIII", b"__text", b"__TEXT",
                        BASE + HDR, len(text_raw), HDR, 0, 0, 0,
                        0x80000400, 0, 0, 0)
    link = struct.pack("<II16sQQQQIIII", LC_SEGMENT_64, 72, b"__LINKEDIT",
                       BASE + text_filesize, link_vmsize, text_filesize,
                       link_size, 1, 1, 0, 0)
    head = hdr + pz + text + link
    for c in cmds:
        head += c
    assert len(head) == HDR

    body = head + text_padded + meta
    sig = code_signature(sig_off, nslots, body, text_filesize)
    return body + sig


def code_signature(code_limit: int, nslots: int, body: bytes, exec_limit: int) -> bytes:
    hashes = b"".join(
        hashlib.sha256(body[i * PAGE:min((i + 1) * PAGE, code_limit)]).digest()
        for i in range(nslots))
    cdlen = 96 + 32 * nslots
    cd = struct.pack(">9I", 0xFADE0C02, cdlen, 0x20400, 0x20002,
                     96, 88, 0, nslots, code_limit)
    cd += struct.pack(">4B", 32, 2, 0, 0x0E)
    cd += struct.pack(">4I", 0, 0, 0, 0)
    cd += struct.pack(">4Q", 0, 0, exec_limit, 1)
    cd += b"zincar\0\0" + hashes
    return struct.pack(">III", 0xFADE0CC0, 20 + cdlen, 1) + \
        struct.pack(">II", 0, 20) + cd


def main(argv: list[str]) -> int:
    if len(argv) < 2:
        print("usage: arm64asm.py <file.s> [-o out]", file=sys.stderr)
        return 2
    src = Path(argv[1])
    out = None
    if len(argv) >= 4 and argv[2] == "-o":
        out = Path(argv[3])
    text = src.read_text(encoding="utf-8").splitlines()
    try:
        blob = build(text)
    except AsmError as e:
        print(f"arm64asm: {e}", file=sys.stderr)
        return 1
    if out is None:
        sys.stdout.buffer.write(blob)
    else:
        out.write_bytes(blob)
        out.chmod(0o755)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
