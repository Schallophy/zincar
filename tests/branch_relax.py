"""Byte and execution checks for explicit x86 short-branch relaxation."""
import argparse
import os
from pathlib import Path
import platform
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

TARGETS = ("linux-x86_64", "macos-x86_64", "windows-x86_64")


def read(image, fmt, offset):
    return struct.unpack_from("<" + fmt, image, offset)[0]


def entry(image, target, address=None):
    """Map a virtual address (the entry by default) to its file offset."""
    if target == "linux-x86_64":
        assert image[:4] == b"\x7fELF"
        ip = read(image, "Q", 24) if address is None else address
        p = read(image, "Q", 32)
        step = read(image, "H", 54)
        for _ in range(read(image, "H", 56)):
            va = read(image, "Q", p + 16)
            offset = read(image, "Q", p + 8)
            size = read(image, "Q", p + 32)
            if read(image, "I", p) == 1 and va <= ip < va + size:
                return offset + ip - va, ip
            p += step
    elif target == "windows-x86_64":
        assert image[:2] == b"MZ"
        pe = read(image, "I", 60)
        assert image[pe:pe + 4] == b"PE\0\0"
        optional = pe + 24
        base = read(image, "Q", optional + 24)
        rva = read(image, "I", optional + 16) if address is None else address - base
        p = optional + read(image, "H", pe + 20)
        for _ in range(read(image, "H", pe + 6)):
            va = read(image, "I", p + 12)
            size = read(image, "I", p + 16)
            offset = read(image, "I", p + 20)
            if va <= rva < va + size:
                return offset + rva - va, base + rva
            p += 40
    else:
        assert image[:4] == b"\xcf\xfa\xed\xfe"
        p = 32
        segments = []
        ip = None
        for _ in range(read(image, "I", 16)):
            cmd = read(image, "I", p)
            size = read(image, "I", p + 4)
            assert size >= 8
            if cmd == 0x19:
                segments.append((read(image, "Q", p + 24), read(image, "Q", p + 40),
                                 read(image, "Q", p + 48)))
            if cmd == 5:  # LC_UNIXTHREAD; register 16 is RIP.
                ip = read(image, "Q", p + 16 + 16 * 8)
            p += size
        if address is not None:
            ip = address
        for va, offset, size in segments:
            if ip is not None and va <= ip < va + size:
                return offset + ip - va, ip
    raise AssertionError(f"{target} entry did not map to a file offset")


def exercise(assembler, root, work, *, env=None):
    source = work / "short branch cases.cas"

    def assemble(text, target, *, relax=True, reject=False):
        source.write_bytes(("_start:\n" + text).encode("ascii"))
        command = [str(assembler.resolve()), str(source), "--target=" + target]
        if relax:
            command.append("--relax-branches")
        run = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=20)
        if reject:
            assert run.returncode != 0 and not run.stdout, (command, run)
            return run.stderr
        assert run.returncode == 0 and not run.stderr, (command, run)
        return run.stdout

    def code(text, target, **kw):
        image = assemble(text, target, **kw)
        offset, _ = entry(image, target)
        return image[offset:]

    def near(head, displacement):
        return head + displacement.to_bytes(4, "little", signed=True)

    for target in TARGETS:
        for mnemonic, short, long in (("jmp", b"\xeb", b"\xe9"), ("je", b"\x74", b"\x0f\x84")):
            for padding in (127, 128):
                source_text = f"{mnemonic} done\n.zero {padding}\ndone: ret\n"
                expected = short + b"\x7f" if padding == 127 else near(long, padding)
                assert code(source_text, target).startswith(expected), (target, mnemonic, padding)
                assert code(source_text, target, relax=False).startswith(near(long, padding))
            for padding in (126, 127):
                source_text = f"begin:\n.zero {padding}\n{mnemonic} begin\n"
                expected = short + b"\x80" if padding == 126 else near(long, -padding - len(long) - 4)
                assert code(source_text, target)[padding:].startswith(expected), (target, mnemonic, padding)

        # Initially the first distance is 128. Shrinking the second branch makes
        # it 125, so the first must be reconsidered without another parse.
        prefix = ".stack 16\n" if target == "windows-x86_64" else ""
        cascade = prefix + "jmp far\njmp far\n.zero 123\nfar: ret\n"
        long_image = assemble(cascade, target, relax=False)
        short_image = assemble(cascade, target)
        assert short_image == assemble(cascade, target), target
        assert short_image[entry(short_image, target)[0]:].startswith(b"\xeb\x7d\xeb\x7b")
        assert long_image[entry(long_image, target)[0]:].startswith(near(b"\xe9", 128))

        cross_data = ("jmp data_label\njmp .s1\njmp local\n"
                      "local: mov rax,.g1\nret\n.data\n.s1:\n.ascii \"text tail\"\n"
                      ".data\n.g1:\n.quad local\ndata_label:\n.quad .s1\n")
        cross_image = assemble(cross_data, target)
        cross_off, cross_ip = entry(cross_image, target)
        data_code = cross_image[cross_off:]
        assert data_code[0] == data_code[5] == 0xe9 and data_code[10:12] == b"\xeb\0", target
        data_va = cross_ip + 5 + read(data_code, "i", 1)
        ro_va = cross_ip + 10 + read(data_code, "i", 6)
        assert cross_image[entry(cross_image, target, ro_va)[0]:].startswith(b"text tail"), target
        assert read(cross_image, "Q", entry(cross_image, target, data_va)[0]) == ro_va, target
        assert data_code[12:14] == b"\x48\xb8", target
        global_va = read(data_code, "Q", 14)
        assert read(cross_image, "Q", entry(cross_image, target, global_va)[0]) == cross_ip + 12, target
        if target == "windows-x86_64":
            pe_opt = read(cross_image, "I", 60) + 24
            base = read(cross_image, "Q", pe_opt + 24)
            reloc = read(cross_image, "I", pe_opt + 112 + 5 * 8)
            r = entry(cross_image, target, base + reloc)[0]
            assert read(cross_image, "I", r) == ((cross_ip + 14 - base) & ~4095)
            assert read(cross_image, "H", r + 8) == (0xa000 | ((cross_ip + 14 - base) & 4095))
        _, ip = entry(assemble("ret\n", target), target)
        numeric = f"jmp {ip + 12}\njmp local\nlocal: ret\n"
        numeric_code = code(numeric, target)
        assert numeric_code.startswith(near(b"\xe9", 7) + b"\xeb\0\xc3"), target
        assert b"undefined symbol" in assemble("jmp nowhere\n", target, reject=True)

        if target == "windows-x86_64":
            # Stack metadata is seen several times internally, but is neither
            # lost nor mistaken for duplicate source directives.
            off = read(short_image, "I", 60) + 24
            old_off = read(long_image, "I", 60) + 24
            assert read(short_image, "Q", off + 72) == 16 * 1024 * 1024
            assert short_image[off + 72:off + 88] == long_image[old_off + 72:old_off + 88]
            assert b"duplicate .stack" in assemble(".stack 1\n.stack 2\nret\n", target, reject=True)
            p = off + read(short_image, "H", off - 4)
            text_size = read(short_image, "I", p + 8)
            raw_size = read(short_image, "I", p + 16)
            raw = read(short_image, "I", p + 20)
            assert not any(short_image[raw + text_size:raw + raw_size]), "stale padding"

    # A size expression can depend on the old absolute address. Retain the
    # byte-identical long layout; do not emit a shortened prefix then truncate.
    symbolic = "jmp done\ndone: ret\n.data\n.zero done\n"
    assert assemble(symbolic, "linux-x86_64") == assemble(symbolic, "linux-x86_64", relax=False)
    assert b"Unknown pseudo-instruction" in assemble(".p2align 4\nret\n", "linux-x86_64", reject=True)

    # A real process executes the selected branch wherever the host OS can run
    # the x86-64 image without an emulation dependency.
    arch = platform.machine().lower()
    if arch in ("amd64", "x86_64"):
        executable = work / ("branch-run.exe" if sys.platform == "win32" else "branch-run")
        if sys.platform == "win32":
            target = "windows-x86_64"
            prefix = ".stack 16\n.import KERNEL32.dll ExitProcess\n"
            code_tail = "sub rsp,40\nmov ecx,42\ncallimp ExitProcess\nret\n"
        elif sys.platform == "darwin":
            target = "macos-x86_64"
            prefix = ""
            code_tail = "mov eax,33554433\nmov edi,42\nsyscall\n"
        else:
            target = "linux-x86_64"
            prefix = ""
            code_tail = "mov eax,60\nmov edi,42\nsyscall\n"
        program = prefix + "jmp done\n.byte 204\n.zero 126\ndone:\n" + code_tail
        executable.write_bytes(assemble(program, target))
        if sys.platform != "win32":
            executable.chmod(0o755)
        run = subprocess.run([executable], cwd=work, env=env, capture_output=True, timeout=20)
        assert (run.returncode, run.stdout, run.stderr) == (42, b"", b""), run


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("assembler", type=Path)
    parser.add_argument("--tmpdir", type=Path)
    args = parser.parse_args()
    with TemporaryDirectory(dir=args.tmpdir) as directory:
        exercise(args.assembler, Path.cwd(), Path(directory), env=os.environ)
    print("short branches: three formats, all boundaries, cascade, fixups and host execution passed")
