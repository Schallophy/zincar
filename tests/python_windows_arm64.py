"""Cross-PE structure/parity plus real runtime checks on Windows ARM64."""
import argparse
import ctypes
import os
import platform
import shutil
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TARGET = "--target=windows-aarch64"
FIXTURE = ROOT / "tests/fixtures/python-windows-arm64.zcr"


def run(args, **kwargs):
    return subprocess.run(args, cwd=ROOT, capture_output=True, timeout=60,
                          env={**os.environ, "PYTHONDONTWRITEBYTECODE": "1"}, **kwargs)


def build(source, *args, code=0):
    p = run([sys.executable, "-B", ROOT / "zincarc", source, *args])
    assert p.returncode == code, (p.args, p.returncode, p.stdout, p.stderr)
    return p


def check_pe(data, generated=False):
    assert data[:2] == b"MZ"
    header, = struct.unpack_from("<I", data, 0x3C)
    assert data[header:header + 6] == b"PE\0\0\x64\xAA", "expected native ARM64 PE"
    if generated:
        opt = header + 24
        assert struct.unpack_from("<H", data, opt)[0] == 0x20B
        assert struct.unpack_from("<H", data, opt + 68)[0] == 3  # console
        for directory in (1, 3, 12):  # imports, unwind, and IAT
            assert all(struct.unpack_from("<II", data, opt + 112 + directory * 8))
        for name in (b"GetCommandLineW", b"CommandLineToArgvW", b"CreateFileW", b"ExitProcess"):
            assert name + b"\x00" in data


def assert_native_windows():
    from ctypes import wintypes
    assert platform.system() == "Windows"
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    current = kernel.GetCurrentProcess
    current.argtypes = []
    current.restype = wintypes.HANDLE
    query = kernel.IsWow64Process2
    query.argtypes = [wintypes.HANDLE, ctypes.POINTER(ctypes.c_ushort),
                      ctypes.POINTER(ctypes.c_ushort)]
    query.restype = wintypes.BOOL
    process, native = ctypes.c_ushort(), ctypes.c_ushort()
    assert query(current(), ctypes.byref(process), ctypes.byref(native))
    assert (process.value, native.value) == (0, 0xAA64), (process.value, native.value)
    for path in (sys.executable, shutil.which(os.environ.get("ZINCAR_WINDOWS_ARM64_CLANG", "clang")),
                 shutil.which(os.environ.get("ZINCAR_WINDOWS_ARM64_LLD", "lld-link"))):
        assert path
        check_pe(Path(path).read_bytes())
    print("Native Windows ARM64 host, Python, clang and lld-link confirmed")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--native", action="store_true", help="require real Windows ARM64 execution")
    args = parser.parse_args()
    if args.native:
        assert_native_windows()
    with tempfile.TemporaryDirectory(prefix="zincar ARM64 ") as root:
        work = Path(root)
        out = work / "main.exe"
        build(FIXTURE, TARGET, "-o", out)
        expected = out.read_bytes()
        check_pe(expected, True)
        assert build(FIXTURE, TARGET, "-o", "-").stdout == expected
        asm = build(FIXTURE, TARGET, "--emit=asm").stdout
        assert b".seh_proc cfn_sum10" in asm and b"bl zcr_stack_probe" in asm
        assert b"enter zcr_windows_start" in asm
        toy = work / "entry.zcr"
        # The source is outside the checkout, with relative nested includes
        # and spaces in directory names. A lost parent path is not masked by cwd.
        included = work / "with space" / "sub"
        included.mkdir(parents=True)
        (work / "helper.zcr").write_text("fn answer() { return 42; }\n", encoding="ascii")
        (included / "sibling.zcr").write_text(
            'include "../../helper.zcr";\n', encoding="ascii")
        toy.write_text('include "with space/sub/sibling.zcr";\n'
                       'fn main() { return answer(); }\n', encoding="utf-8")
        assert b"fn answer" in build(toy, TARGET, "--emit=ir").stdout
        bad = work / "invalid.zcr"
        bad.write_text("fn main(a,b,c) { return 0; }\n", encoding="ascii")
        assert b"entry point supports main with 0, 1 or 2 parameters" in build(
            bad, TARGET, "-o", work / "invalid.exe", code=1).stderr
        assert not (work / "invalid.exe").exists()
        stage = work / "asmprint.exe"
        build(ROOT / "seed/asmprint.zcr", TARGET, "-o", stage)
        check_pe(stage.read_bytes(), True)
        if args.native:
            build(FIXTURE, "-o", out)
            assert out.read_bytes() == expected
            sample = work / "\u6570\u636e α.bin"
            sample.write_bytes(b"\xA1")
            pipe = bytes(range(256))
            p = run([out, "", "with space", "\u6d4b\u8bd5", sample, work / "missing.bin"], input=pipe)
            assert (p.returncode, p.stdout, p.stderr) == (42, pipe, b"arm64 ready"), p
            ir = work / "\u7f16\u8bd1\u5668 input.ir"
            ir.write_bytes(build(toy, TARGET, "--emit=ir").stdout)
            p = run([stage, ir])
            assert p.returncode == 0 and p.stderr == b"" and b"_start" in p.stdout, p
    print("WINDOWS ARM64 PYTHON PASS " + ("native runtime + PE" if args.native else "cross-PE only"))


if __name__ == "__main__":
    main()
