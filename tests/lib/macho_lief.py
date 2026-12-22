import sys, pathlib, struct, hashlib
import lief

tmp = pathlib.Path(sys.argv[1])
PAGE = 0x1000
HDR = 448
CD_HASH_OFF = 96
SB_HDR = 20

bad = 0
for name in ("hello", "fib", "mem", "loopalloc", "sum10"):
    p = tmp / f"{name}.m"
    if not p.exists():
        print(f"  FAIL {name}: no artifact")
        bad += 1
        continue
    raw = p.read_bytes()
    size = len(raw)
    m = lief.MachO.parse(str(p)).at(0)
    h = m.header
    segs = [c for c in m.commands if isinstance(c, lief.MachO.SegmentCommand)]
    threads = [c for c in m.commands if isinstance(c, lief.MachO.ThreadCommand)]
    sigs = [c for c in m.commands if type(c).__name__ == "CodeSignature"]
    problems = []

    if h.magic != 0xFEEDFACF:
        problems.append(f"magic={hex(h.magic)}")
    if h.nb_cmds != 5:
        problems.append(f"ncmds={h.nb_cmds} (expected 5)")
    if len(segs) != 3:
        problems.append(f"segment count {len(segs)} (expected 3: __PAGEZERO/__TEXT/__LINKEDIT)")
    if any(isinstance(c, lief.MachO.MainCommand) for c in m.commands):
        problems.append("has LC_MAIN (kernel SIGKILLs without dyld)")
    if len(threads) != 1:
        problems.append(f"LC_UNIXTHREAD count {len(threads)} (expected 1)")
    if len(sigs) != 1:
        problems.append(f"LC_CODE_SIGNATURE count {len(sigs)} (expected 1)")
    if problems:
        print(f"  FAIL {name}: {', '.join(problems)}")
        bad += 1
        continue

    zero = [s for s in segs if s.name == "__PAGEZERO"]
    text = [s for s in segs if s.name == "__TEXT"]
    link = [s for s in segs if s.name == "__LINKEDIT"]
    if len(zero) != 1 or len(text) != 1 or len(link) != 1:
        print(f"  FAIL {name}: segment name not __PAGEZERO / __TEXT / __LINKEDIT")
        bad += 1
        continue
    seg, le, th, sg = text[0], link[0], threads[0], sigs[0]

    pz = zero[0]
    if pz.virtual_address != 0 or pz.virtual_size != 0x100000000:
        problems.append(f"__PAGEZERO {hex(pz.virtual_address)}/{hex(pz.virtual_size)}")
    if pz.file_offset != 0 or pz.file_size != 0:
        problems.append(f"__PAGEZERO fileoff={pz.file_offset} filesize={pz.file_size}")
    if pz.init_protection != 0:
        problems.append(f"__PAGEZERO initprot={pz.init_protection}")

    if seg.file_offset != 0:
        problems.append(f"__TEXT fileoff={seg.file_offset}")
    if seg.virtual_size % PAGE:
        problems.append(f"__TEXT vmsize={hex(seg.virtual_size)} not page-aligned")
    if seg.virtual_size < seg.file_size:
        problems.append(f"__TEXT vmsize < filesize")
    if seg.init_protection != 5:
        problems.append(f"__TEXT initprot={seg.init_protection} (should be 5)")
    if le.file_offset != seg.file_size:
        problems.append(f"__LINKEDIT fileoff={le.file_offset} != __TEXT filesize={seg.file_size}")
    if le.file_offset + le.file_size != size:
        problems.append(f"End of __LINKEDIT {le.file_offset + le.file_size} != file {size}")

    if th.flavor != 4:
        problems.append(f"flavor={th.flavor} (expected 4)")
    if th.count != 42:
        problems.append(f"count={th.count} (should be 42)")
    if th.pc != 0x100000000 + HDR:
        problems.append(f"rip={hex(th.pc)} (expected {hex(0x100000000 + HDR)})")
    if m.entrypoint != th.pc:
        problems.append(f"lief entry {hex(m.entrypoint)} != rip {hex(th.pc)}")

    if sg.data_offset != seg.file_size:
        problems.append(f"signature dataoff={sg.data_offset} != codeLimit {seg.file_size}")
    if sg.data_size != le.file_size:
        problems.append(f"signature datasize={sg.data_size} != __LINKEDIT filesize {le.file_size}")

    sb = raw[sg.data_offset:sg.data_offset + sg.data_size]
    sbmagic, sblen, sbcount = struct.unpack_from(">III", sb, 0)
    slot_type, slot_off = struct.unpack_from(">II", sb, 12)
    if sbmagic != 0xFADE0CC0:
        problems.append(f"SuperBlob magic={hex(sbmagic)}")
    if sblen != sg.data_size:
        problems.append(f"SuperBlob length={sblen} != datasize {sg.data_size}")
    if sbcount != 1 or slot_type != 0:
        problems.append(f"SuperBlob count={sbcount} type={slot_type}")
    cd = sb[slot_off:]
    (cdmagic, cdlen, cdver, cdflags, hashoff, identoff,
     nspec, ncode, codelimit) = struct.unpack_from(">9I", cd, 0)
    hashsize, hashtype, platform, pagesize = struct.unpack_from(">4B", cd, 36)
    if cdmagic != 0xFADE0C02:
        problems.append(f"CodeDirectory magic={hex(cdmagic)}")
    if cdver != 0x20400:
        problems.append(f"version={hex(cdver)}")
    if cdflags != 0x20002:
        problems.append(f"flags={cdflags} (should be 0x20002)")
    if hashsize != 32 or hashtype != 2:
        problems.append(f"hashSize={hashsize} hashType={hashtype}")
    if pagesize != 12:
        problems.append(f"pageSize={pagesize} (should be 12)")
    if codelimit != sg.data_offset:
        problems.append(f"codeLimit={codelimit} != dataoff {sg.data_offset}")
    if codelimit % PAGE:
        problems.append(f"codeLimit={codelimit} not page-aligned")
    if cdlen < 108:
        problems.append(f"CodeDirectory length={cdlen} < 108")
    if ncode != codelimit // PAGE:
        problems.append(f"nCodeSlots={ncode} != codeLimit/4096")
    ident = cd[identoff:cd.index(b"\0", identoff)]
    if ident != b"zincar":
        problems.append(f"ident={ident!r}")
    for i in range(ncode):
        page = raw[i * PAGE:min((i + 1) * PAGE, codelimit)]
        if cd[hashoff + i * 32:hashoff + (i + 1) * 32] != hashlib.sha256(page).digest():
            problems.append(f"page {i} hash mismatch"); break

    if problems:
        print(f"  FAIL {name}: {', '.join(problems)}")
        bad += 1
    else:
        print(f"  PASS {name}: rip={hex(th.pc)} "
              f"codeLimit={codelimit} page hashes {ncode}xSHA-256")
sys.exit(1 if bad else 0)
