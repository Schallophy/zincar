#!/usr/bin/env python3
"""Assemble the Python Linux AArch64 backend's subset into a static ELF64."""

import argparse
import re
import struct
import sys
from pathlib import Path

if __package__ in (None, ""):
    from arm64asm import AsmError, encode, parse
else:
    from .arm64asm import AsmError, encode, parse

# Map on hosts with 4, 16 or 64 KiB kernel pages. Keep writable data in a
# distinct mapping, and do not request an executable process stack.
LOAD_ALIGN = 65536
BASE = 0x400000
EH_SIZE = 64
PH_SIZE = 56
PT_LOAD = 1
PT_GNU_STACK = 0x6474E551
PF_R, PF_W, PF_X = 4, 2, 1

_LO12 = re.compile(r"(:lo12:)([A-Za-z_.][A-Za-z0-9_.]*)$")


def build(lines):
    text, data_items, code_size = parse(lines)
    data = bytearray()
    labels = {}
    ph_count = 2 + int(bool(data_items))
    code_offset = EH_SIZE + PH_SIZE * ph_count
    text_end = code_offset + code_size
    data_offset = (text_end + LOAD_ALIGN - 1) & -LOAD_ALIGN

    def label(name, address):
        if name in labels:
            raise AsmError(f"duplicate label: {name}")
        labels[name] = address

    for kind, value in data_items:
        if kind == "align":
            data.extend(bytes(-len(data) % value))
        elif kind == "bytes":
            data.extend(value)
        else:
            label(value, BASE + data_offset + len(data))
    for item in text:
        if item[0] == "label":
            label(item[1], BASE + code_offset + item[2])
    entry = labels.get("_start")
    if entry is None or not BASE + code_offset <= entry < BASE + text_end:
        raise AsmError("missing _start in the text section")

    code = bytearray()
    for item in text:
        if item[0] == "insn":
            # The common encoder already implements the immediate field;
            # adapt GNU-style low-12 relocation syntax at the format boundary.
            insn = _LO12.sub(r"\2@PAGEOFF", item[1])
            try:
                word = encode(insn, BASE + code_offset + item[2], labels)
            except KeyError as exc:
                raise AsmError(f"unresolved operand {exc}: {item[1]}") from exc
            code.extend(struct.pack("<I", word))

    ident = b"\x7fELF\x02\x01\x01" + bytes(9)
    hdr = struct.pack("<16sHHIQQQIHHHHHH", ident, 2, 183, 1, entry, EH_SIZE, 0, 0,
                      EH_SIZE, PH_SIZE, ph_count, 0, 0, 0)

    def segment(kind, flags, off, address, size, alignment):
        return struct.pack("<IIQQQQQQ", kind, flags, off, address, address, size, size, alignment)

    ph = segment(PT_LOAD, PF_R | PF_X, 0, BASE, text_end, LOAD_ALIGN)
    if data_items:
        ph += segment(PT_LOAD, PF_R | PF_W, data_offset, BASE + data_offset, len(data), LOAD_ALIGN)
    ph += segment(PT_GNU_STACK, PF_R | PF_W, 0, 0, 0, 16)
    image = hdr + ph + code
    if data_items:
        image += bytes(data_offset - text_end) + data
    return image


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("source", type=Path)
    parser.add_argument("-o", type=Path)
    args = parser.parse_args()
    try:
        blob = build(args.source.read_text(encoding="utf-8").splitlines())
        if args.o is None:
            sys.stdout.buffer.write(blob)
        else:
            args.o.write_bytes(blob)
            args.o.chmod(0o755)
    except (AsmError, OSError, ValueError) as exc:
        print(f"linux-aarch64 assembler: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
