"""Bounded in-memory linker for one Zincar ARM64 Windows COFF translation unit.

Only the ARM64 static runtime's RVA-based relocations and known DLL symbols
are supported. Neither the general AOT linker nor a temporary file is used.
"""
from struct import calcsize, pack, pack_into, unpack_from
import subprocess

from cc.windows_aarch64_link import IMPORTS, tool

CAP = 16 * 1024 * 1024


def align(n, by):
    return (n + by - 1) & -by


def require(ok, reason):
    if not ok:
        raise ValueError("unsupported Zincar ARM64 COFF: " + reason)


def assemble(asm):
    clang = tool("ZINCAR_WINDOWS_ARM64_CLANG", "clang")
    result = subprocess.run([clang, "-cc1as", "-triple", "aarch64-pc-windows-msvc",
                             "-filetype", "obj", "-o", "-", "-"],
                            input=asm.encode("utf-8"), capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip())
    return result.stdout


def link_image(obj):
    def part(at, n):
        require(0 <= at <= len(obj) and n <= len(obj) - at, "truncated table")
        return obj[at:at + n]

    def unpack(fmt, at):
        return unpack_from(fmt, part(at, calcsize(fmt)))

    require(len(obj) <= CAP, "object size")
    machine, count, _, symoff, nsyms, optional, flags = unpack("<HHIIIHH", 0)
    require(machine == 0xaa64 and count == 5 and not optional and not flags, "header")
    sections = {}
    lookup = []
    for i in range(count):
        name, vs, va, n, at, rel, line, nr, nl, attrs = unpack("<8sIIIIIIHHI", 20 + 40 * i)
        name = name.rstrip(b"\0")
        require(name in (b".text", b".data", b".bss", b".xdata", b".pdata")
                and name not in sections and not (vs or va or line or nl), "section")
        require(name != b".bss" or not (n or nr), "nonempty bss")
        require(not attrs & 0x01000000, "extended relocation count")
        sections[name] = bytearray(part(at, n)), part(rel, nr * 10)
        lookup.append(name)
    require(symoff >= 20 + 40 * count and nsyms < CAP // 18, "symbol table")
    str_at = symoff + 18 * nsyms
    length, = unpack("<I", str_at)
    require(length >= 4 and str_at + length == len(obj), "string table")
    strings = part(str_at, length)
    symbols = {}
    i = 0
    while i < nsyms:
        raw, value, sec, _, storage, aux = unpack("<8sIhHBB", symoff + 18 * i)
        if raw[:4] == bytes(4):
            offset, = unpack_from("<I", raw, 4)
            require(4 <= offset < len(strings), "symbol name")
            end = strings.find(b"\0", offset)
            require(end >= 0, "unterminated symbol")
            raw = strings[offset:end]
        name = raw.rstrip(b"\0")
        require(aux < nsyms - i, "aux symbol count")
        symbols[i] = name, value, sec, storage
        i += 1 + aux
    used = set()
    for _, rels in sections.values():
        for at in range(0, len(rels), 10):
            _, index, _ = unpack_from("<IIH", rels, at)
            require(index in symbols, "relocation symbol")
            name, value, sec, storage = symbols[index]
            if not sec:
                require(storage == 2 and not value and name.startswith(b"__imp_"), "external symbol")
                used.add(name[6:])
    text, data, xdata, pdata = (sections[k][0] for k in (b".text", b".data", b".xdata", b".pdata"))
    ro = bytearray(xdata)
    ro_rva = align(4096 + len(text), 4096)

    def alloc(chunk, alignment=1):
        ro.extend(bytes(align(len(ro), alignment) - len(ro)))
        address = ro_rva + len(ro)
        ro.extend(chunk)
        return address

    groups = [(dll, [n.encode() for n in sorted(names) if n.encode() in used])
              for dll, names in IMPORTS.items()]
    groups = [(dll, names) for dll, names in groups if names]
    require({n for _, names in groups for n in names} == used and groups, "import allowlist")
    desc_size = 20 * (len(groups) + 1)
    descriptor = alloc(bytes(desc_size), 4)
    thunks = {}
    address_tables = []
    for dll, names in groups:
        dll_rva = alloc(dll.encode() + b".dll\0")
        hints = [alloc(b"\0\0" + name + b"\0", 2) for name in names]
        entries = b"".join(pack("<Q", hint) for hint in hints) + bytes(8)
        ilt = alloc(entries, 8)
        address_tables.append((names, entries, ilt, dll_rva))
    iat = 0
    for i, (names, entries, ilt, dll_rva) in enumerate(address_tables):
        slot = alloc(entries, 8)
        if i == 0:
            iat = slot
        pack_into("<IIIII", ro, descriptor - ro_rva + i * 20, ilt, 0, 0, dll_rva, slot)
        thunks.update((b"__imp_" + n, slot + j * 8) for j, n in enumerate(names))
    iat_size = ro_rva + len(ro) - iat
    data_rva = align(ro_rva + len(ro), 4096)
    pdata_rva = align(data_rva + len(data), 4096)
    bases = {b".text": 4096, b".data": data_rva, b".xdata": ro_rva, b".pdata": pdata_rva}

    def target(name, value, sec, _storage):
        if not sec:
            require(name in thunks, "unresolved import")
            return thunks[name]
        require(1 <= sec <= len(lookup) and lookup[sec - 1] in bases, "symbol section")
        k = lookup[sec - 1]
        require(value <= len(sections[k][0]), "symbol value")
        return bases[k] + value

    for section, (raw, rels) in sections.items():
        seen = set()
        for at in range(0, len(rels), 10):
            loc, index, kind = unpack_from("<IIH", rels, at)
            address = target(*symbols[index])
            require(loc % 4 == 0 and loc + 4 <= len(raw) and loc not in seen, "relocation site")
            seen.add(loc)
            op, = unpack_from("<I", raw, loc)
            if section == b".pdata" and kind == 2:  # ADDR32NB, COFF field holds an addend
                op += address
            elif section == b".text" and kind == 4:  # PAGEBASE_REL21 / ADRP
                require(op & 0x9fffffe0 == 0x90000000, "ADRP encoding or addend")
                delta = (address >> 12) - ((bases[section] + loc) >> 12)
                require(-(1 << 20) <= delta < 1 << 20, "ADRP range")
                op |= (delta & 3) << 29 | ((delta >> 2) & 0x7ffff) << 5
            elif section == b".text" and kind == 6:  # PAGEOFFSET_12A / ADD
                require(op & 0xfffffc00 == 0x91000000, "ADD encoding or addend")
                op |= (address & 4095) << 10
            elif section == b".text" and kind == 7:  # PAGEOFFSET_12L / LDR xN
                require(op & 0xfffffc00 == 0xf9400000 and address % 8 == 0, "LDR encoding or addend")
                op |= ((address & 4095) >> 3) << 10
            else:
                raise ValueError(f"unsupported Zincar ARM64 COFF: relocation {kind} in {section!r}")
            require(op <= 0xffffffff, "relocation overflow")
            pack_into("<I", raw, loc, op)

    entry = [target(*sym) for sym in symbols.values() if sym[0] == b"zcr_windows_start" and sym[2] > 0]
    require(len(entry) == 1 and text and pdata and xdata and len(pdata) % 8 == 0, "entry/unwind")
    records = sorted((pdata[i:i + 8] for i in range(0, len(pdata), 8)),
                     key=lambda record: unpack_from("<I", record)[0])
    pdata[:] = b"".join(records)
    output = [(b".text", 4096, text, 0x60000020), (b".rdata", ro_rva, ro, 0x40000040)]
    if data:
        output.append((b".data", data_rva, data, 0xc0000040))
    output.append((b".pdata", pdata_rva, pdata, 0x40000040))
    file = bytearray(512)
    file[:2] = b"MZ"
    pack_into("<I", file, 60, 64)
    pack_into("<4sHHIIIHH", file, 64, b"PE\0\0", 0xaa64, len(output), 0, 0, 0, 240, 0x22)
    o = 88
    pack_into("<H", file, o, 0x20b)
    pack_into("<II", file, o + 16, entry[0], 4096)
    pack_into("<QII", file, o + 24, 0x140000000, 4096, 512)
    image_end = align(pdata_rva + len(pdata), 4096)
    pack_into("<II", file, o + 56, image_end, 512)
    pack_into("<HHQQQQII", file, o + 68, 3, 0x8160, 512 * 1024 * 1024,
              65536, 1024 * 1024, 4096, 0, 16)
    for index, address, size in ((1, descriptor, desc_size), (3, pdata_rva, len(pdata)),
                                 (12, iat, iat_size)):
        pack_into("<II", file, o + 112 + index * 8, address, size)
    require(image_end <= CAP, "mapped image size")
    for i, (name, rva, raw, attrs) in enumerate(output):
        disk = align(len(raw), 512)
        pack_into("<8sIIIIIIHHI", file, o + 240 + i * 40, name, len(raw), rva, disk,
                  len(file), 0, 0, 0, 0, attrs)
        file.extend(raw)
        file.extend(bytes(disk - len(raw)))
    require(len(file) <= CAP, "PE file size")
    return bytes(file)


def compile_image(asm):
    return link_image(assemble(asm))
