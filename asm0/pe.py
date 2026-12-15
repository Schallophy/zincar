"""A minimal PE32+ (x86-64) executable writer — the cold-start reference for Windows.

The native assembler (compiler/as.zcr) now writes PE32+ itself, and both implementations
must produce the same bytes for the same .cas (tests/windows.zcr compares them). This module
stays as the reference layout and as the assembler the Python seed can fall back on; it is
not the day-to-day path.

Layout:
    [headers 0x200][.text][.rdata][.reloc]
    .text  : code, R+X
    .rdata : static data + import directory + ILT/IAT + hint/name table, R+W
    .reloc : DIR64 base relocations for every absolute label address in .text

The current backend emits six KERNEL32 imports: GetStdHandle, WriteFile, ReadFile,
CreateFileA, CloseHandle and ExitProcess.  The import machinery is general enough for
more names.
"""

from __future__ import annotations

import struct

IMAGE_BASE = 0x140000000
TEXT_RVA = 0x1000
SECTION_ALIGN = 0x1000
FILE_ALIGN = 0x200

IMAGE_FILE_EXECUTABLE_IMAGE = 0x0002
IMAGE_FILE_LARGE_ADDRESS_AWARE = 0x0020
IMAGE_SUBSYSTEM_WINDOWS_CUI = 3
IMAGE_DLLCHARACTERISTICS_DYNAMIC_BASE = 0x0040
IMAGE_DLLCHARACTERISTICS_NX_COMPAT = 0x0100
IMAGE_DLLCHARACTERISTICS_TERMINAL_SERVER_AWARE = 0x8000


def align_up(n: int, a: int) -> int:
    return (n + a - 1) & ~(a - 1)


def _layout_rdata(data: bytes, imports, rdata_rva: int):
    """Build the import structures and return (section bytes, info, slot map)."""
    entries = []          # (dll, names, ilt_off, iat_off)
    buf = bytearray(data)
    cursor = align_up(len(buf), 4)
    desc_off = cursor
    cursor += 20 * (len(imports) + 1)          # one descriptor per DLL + null terminator

    for dll, names in imports:
        cursor = align_up(cursor, 8)
        ilt_off = cursor
        cursor += 8 * (len(names) + 1)
        cursor = align_up(cursor, 8)
        iat_off = cursor
        cursor += 8 * (len(names) + 1)
        entries.append((dll, list(names), ilt_off, iat_off))

    hint_off = {}
    for dll, names, _ilt, _iat in entries:
        for name in names:
            cursor = align_up(cursor, 2)
            hint_off[(dll, name)] = cursor
            cursor += 2 + len(name.encode("ascii")) + 1

    dll_off = {}
    for dll, _names, _ilt, _iat in entries:
        cursor = align_up(cursor, 2)
        dll_off[dll] = cursor
        cursor += len(dll.encode("ascii")) + 1

    if cursor > len(buf):
        buf.extend(b"\x00" * (cursor - len(buf)))

    for i, (dll, names, ilt_off, iat_off) in enumerate(entries):
        struct.pack_into(
            "<IIIII", buf, desc_off + i * 20,
            rdata_rva + ilt_off,       # OriginalFirstThunk (ILT)
            0, 0,                      # TimeDateStamp, ForwarderChain
            rdata_rva + dll_off[dll],  # Name
            rdata_rva + iat_off,       # FirstThunk (IAT)
        )
        for j, name in enumerate(names):
            entry = rdata_rva + hint_off[(dll, name)]
            struct.pack_into("<Q", buf, ilt_off + j * 8, entry)
            struct.pack_into("<Q", buf, iat_off + j * 8, entry)
        raw = dll.encode("ascii") + b"\x00"
        buf[dll_off[dll]:dll_off[dll] + len(raw)] = raw
        for name in names:
            off = hint_off[(dll, name)]
            raw = b"\x00\x00" + name.encode("ascii") + b"\x00"
            buf[off:off + len(raw)] = raw

    slots = {}
    iat_first = None
    iat_last = 0
    for dll, names, _ilt, iat_off in entries:
        iat_first = iat_off if iat_first is None else min(iat_first, iat_off)
        iat_last = max(iat_last, iat_off + 8 * (len(names) + 1))
        for j, name in enumerate(names):
            if name in slots:
                raise ValueError(f"import {name!r} is defined in more than one DLL")
            slots[name] = rdata_rva + iat_off + j * 8

    info = {
        "import_rva": rdata_rva + desc_off,
        "import_size": 20 * (len(imports) + 1),
        "iat_rva": rdata_rva + iat_first if iat_first is not None else 0,
        "iat_size": iat_last - iat_first if iat_first is not None else 0,
        "slots": slots,
    }
    return bytes(buf), info


def _patch_text(text: bytes, text_rva: int, iat_calls, slots) -> bytes:
    out = bytearray(text)
    for off, name in iat_calls:
        if off < 0 or off + 6 > len(out):
            raise ValueError(f"callimp relocation at offset {off} is outside .text")
        if out[off] != 0xFF or out[off + 1] != 0x15:
            raise ValueError(f"callimp relocation at offset {off} is not a FF 15 instruction")
        if name not in slots:
            raise ValueError(f"callimp refers to unknown import {name!r}")
        disp = slots[name] - (text_rva + off + 6)
        if not -2**31 <= disp < 2**31:
            raise ValueError("callimp displacement does not fit in 32 bits")
        struct.pack_into("<i", out, off + 2, disp)
    return bytes(out)


def _build_relocs(abs64, text_rva: int) -> bytes:
    pages = {}
    for off in abs64:
        rva = text_rva + off
        pages.setdefault(rva & ~0xFFF, []).append(rva & 0xFFF)
    out = bytearray()
    for page in sorted(pages):
        offsets = sorted(pages[page])
        block_size = align_up(8 + 2 * len(offsets), 4)
        out += struct.pack("<II", page, block_size)
        for o in offsets:
            out += struct.pack("<H", 0xA000 | o)    # IMAGE_REL_BASED_DIR64
        out += b"\x00" * (block_size - 8 - 2 * len(offsets))
    return bytes(out)


def build_pe(text: bytes, data: bytes, entry_rva: int, rdata_rva: int,
             imports, iat_calls, abs64) -> bytes:
    """Assemble a PE32+ image.

    imports   : [(dll, [function, ...]), ...] in emission order
    iat_calls : [(offset_in_text, function), ...] from the callimp instruction
    abs64     : [offset_in_text, ...] of 8-byte absolute label values
    """
    if entry_rva < TEXT_RVA or entry_rva >= TEXT_RVA + len(text):
        raise ValueError("entry point is outside .text")
    if rdata_rva != TEXT_RVA + align_up(len(text), SECTION_ALIGN):
        raise ValueError("rdata_rva does not follow .text")

    rdata, info = _layout_rdata(data, imports, rdata_rva)
    text = _patch_text(text, TEXT_RVA, iat_calls, info["slots"])
    reloc = _build_relocs(abs64, TEXT_RVA)

    reloc_rva = align_up(rdata_rva + len(rdata), SECTION_ALIGN)
    nsec = 3 if reloc else 2
    headers_size = align_up(0x40 + 4 + 20 + 240 + 40 * nsec, FILE_ALIGN)
    text_raw = align_up(len(text), FILE_ALIGN)
    rdata_raw = align_up(len(rdata), FILE_ALIGN)
    reloc_raw = align_up(len(reloc), FILE_ALIGN)
    text_off = headers_size
    rdata_off = text_off + text_raw
    reloc_off = rdata_off + rdata_raw

    size_image = align_up(max(reloc_rva + len(reloc), rdata_rva + len(rdata)), SECTION_ALIGN)
    size_code = text_raw
    size_init = rdata_raw + reloc_raw
    dllchars = (IMAGE_DLLCHARACTERISTICS_NX_COMPAT |
                IMAGE_DLLCHARACTERISTICS_TERMINAL_SERVER_AWARE)
    if reloc:
        dllchars |= IMAGE_DLLCHARACTERISTICS_DYNAMIC_BASE

    dos = bytearray(0x40)
    dos[0:2] = b"MZ"
    struct.pack_into("<I", dos, 0x3C, 0x40)

    coff = struct.pack(
        "<HHIIIHH",
        0x8664,                    # IMAGE_FILE_MACHINE_AMD64
        nsec,
        0, 0, 0,                   # timestamp, symbol table, symbols
        240,                       # SizeOfOptionalHeader
        IMAGE_FILE_EXECUTABLE_IMAGE | IMAGE_FILE_LARGE_ADDRESS_AWARE,
    )

    opt = bytearray()
    opt += struct.pack("<HBB", 0x20B, 0, 0)
    opt += struct.pack("<III", size_code, size_init, 0)
    opt += struct.pack("<II", entry_rva, TEXT_RVA)
    opt += struct.pack("<Q", IMAGE_BASE)
    opt += struct.pack("<II", SECTION_ALIGN, FILE_ALIGN)
    opt += struct.pack("<HHHHHH", 6, 0, 0, 0, 6, 0)
    opt += struct.pack("<I", 0)
    opt += struct.pack("<III", size_image, headers_size, 0)
    opt += struct.pack("<HH", IMAGE_SUBSYSTEM_WINDOWS_CUI, dllchars)
    opt += struct.pack("<QQQQ", 0x1000000, 0x10000, 0x100000, 0x1000)
    opt += struct.pack("<II", 0, 16)
    dirs = [(0, 0)] * 16
    if imports:
        dirs[1] = (info["import_rva"], info["import_size"])
        dirs[12] = (info["iat_rva"], info["iat_size"])
    if reloc:
        dirs[5] = (reloc_rva, len(reloc))
    for rva, size in dirs:
        opt += struct.pack("<II", rva, size)
    assert len(opt) == 240, len(opt)

    def section(name, vsize, va, rawsize, rawptr, chars):
        return struct.pack(
            "<8sIIIIIIHHI",
            name.encode("ascii"), vsize, va, rawsize, rawptr, 0, 0, 0, 0, chars,
        )

    secs = [
        section(".text", len(text), TEXT_RVA, text_raw, text_off, 0x60000020),
        section(".rdata", len(rdata), rdata_rva, rdata_raw, rdata_off, 0xC0000040),
    ]
    if reloc:
        secs.append(section(".reloc", len(reloc), reloc_rva, reloc_raw, reloc_off, 0x42000040))

    head = bytes(dos) + b"PE\x00\x00" + coff + bytes(opt) + b"".join(secs)
    assert len(head) <= headers_size
    head += b"\x00" * (headers_size - len(head))
    body = text + b"\x00" * (text_raw - len(text))
    body += rdata + b"\x00" * (rdata_raw - len(rdata))
    body += reloc + b"\x00" * (reloc_raw - len(reloc))
    return head + body