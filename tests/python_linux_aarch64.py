#!/usr/bin/env python3
"""Validate the opt-in Linux AArch64 Python compiler; defaults to native-only.

--inspect-only checks cross-built ELF and diagnostics, not execution.
--emulator PATH is useful for development, but not a native acceptance pass.
"""

import argparse
import os
import platform
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "python-linux-aarch64.zcr"
TARGET = "--target=linux-aarch64"
DRIVER = (sys.executable, str(ROOT / "zincarc"))


def checked(*args, **kw):
    result = subprocess.run(args, capture_output=True, timeout=60, **kw)
    if result.returncode:
        raise RuntimeError(f"{args}: exit {result.returncode}, stderr={result.stderr!r}")
    return result.stdout


def validate_elf(blob):
    assert blob[:7] == b"\x7fELF\x02\x01\x01"
    elf_type, machine, version, entry, phoff = struct.unpack_from("<HHIQQ", blob, 16)
    assert (elf_type, machine, version) == (2, 183, 1)  # ET_EXEC, EM_AARCH64
    phsize, phnum = struct.unpack_from("<HH", blob, 54)
    assert phsize == 56
    loads = []
    stack = None
    for i in range(phnum):
        kind, flags, offset, va, _, filesz, memsz, alignment = struct.unpack_from(
            "<IIQQQQQQ", blob, phoff + phsize * i)
        if kind == 1:
            assert filesz == memsz and offset + filesz <= len(blob)
            assert alignment == 65536 and offset % alignment == va % alignment
            loads.append((flags, va, filesz))
        elif kind == 0x6474E551:
            stack = flags
        else:
            raise AssertionError(f"unexpected program header {kind}; no interpreter or loader required")
    assert stack == 6
    assert [flags for flags, _, _ in loads] == [5, 6]
    _, address, size = loads[0]
    assert address <= entry < address + size
    assert ((address + size + 65535) & -65536) <= loads[1][1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--inspect-only", action="store_true")
    mode.add_argument("--emulator", metavar="PATH")
    args = parser.parse_args()
    native_host = (platform.system() == "Linux"
                   and platform.machine().lower() in ("aarch64", "arm64")
                   and sys.maxsize > 2**32)
    if not (native_host or args.inspect_only or args.emulator):
        parser.error("native acceptance requires a 64-bit Linux AArch64 Python host")

    with tempfile.TemporaryDirectory(prefix="zincar-arm64-") as tmp:
        work = Path(tmp)
        binary = work / "test executable"
        blob = checked(*DRIVER, str(FIXTURE), TARGET, "-o", "-", cwd=work)
        validate_elf(blob)
        checked(*DRIVER, str(FIXTURE), TARGET, "-o", str(binary), cwd=work)
        assert binary.read_bytes() == blob
        assert os.access(binary, os.X_OK)
        assembly = checked(*DRIVER, str(FIXTURE), TARGET, "--emit=asm", cwd=work)
        assert b":lo12:" in assembly and b"@PAGEOFF" not in assembly
        assert b"svc #0" in assembly and b"svc #0x80" not in assembly
        if native_host and not (args.inspect_only or args.emulator):
            # The host default must select the literal same target.
            native_default = checked(*DRIVER, str(FIXTURE), "-o", "-", cwd=work)
            assert native_default == blob

        fail = work / "bad.zcr"
        fail.write_text("fn main(n) { let p = alloc(n); return 0; }\n", encoding="utf-8")
        error = subprocess.run((*DRIVER, str(fail), TARGET), cwd=work,
                               capture_output=True, timeout=60)
        assert error.returncode == 1 and b"alloc" in error.stderr and not error.stdout

        if not args.inspect_only:
            data = b"\0\xff\r\nZ"
            relative = "\u8f93\u5165 file"
            (work / relative).write_bytes(data)
            received = bytes(range(256)) * 81
            prefix = (args.emulator,) if args.emulator else ()
            run = subprocess.run((*prefix, str(binary), "--a \u4e2d\u6587", "", relative),
                                 input=received, capture_output=True, cwd=work, timeout=60)
            assert run.returncode == 42, run
            assert run.stderr == b"stderr\n", run
            assert run.stdout == data + "--a \u4e2d\u6587".encode() + received, run.stdout[:80]

    mode = "ELF only" if args.inspect_only else ("emulated" if args.emulator else "native")
    print(f"Linux AArch64 Python backend PASS ({mode})")


if __name__ == "__main__":
    main()
