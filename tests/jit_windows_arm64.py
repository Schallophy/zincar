"""Host-side checks of the native ARM64 COFF linker using formal Zincar output."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PROBE = r"""
#include <stdio.h>
#include "jit_windows_arm64_coff.h"
int main(void) {
    unsigned char *input = malloc(ARM64_JIT_CAP);
    if (!input) return 2;
    size_t got = fread(input, 1, ARM64_JIT_CAP, stdin), size = 0;
    unsigned char *pe = arm_link_coff(input, got, &size);
    free(input);
    if (!pe) return 1;
    int ok = fwrite(pe, 1, size, stdout) == size;
    free(pe);
    return !ok;
}
"""


def check(args, code=0, data=None):
    p = subprocess.run(args, input=data, capture_output=True, timeout=900, cwd=ROOT)
    assert p.returncode == code, p
    return p.stdout


def put(data, offset, value, fmt="<I"):
    result = bytearray(data)
    struct.pack_into(fmt, result, offset, value)
    return result


def main():
    driver = [sys.executable, "-B", ROOT / "bin/zincar"]
    clang = os.environ.get("ZINCAR_WINDOWS_ARM64_CLANG", "clang")
    asm_cmd = [clang, "-cc1as", "-triple", "aarch64-pc-windows-msvc",
               "-filetype", "obj", "-o", "-", "-"]
    fixture = ROOT / "tests/fixtures/windows-arm64-aot.zcr"
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        c, exe = work / "link.c", work / "link"
        c.write_text(PROBE, encoding="ascii")
        check(["cc", "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", ROOT / "tools", c, "-o", exe])
        small = work / "empty.zcr"
        small.write_text("fn main() i64 { return 0; }\n", encoding="ascii")
        filter_source = work / "filter.zcr"
        filter_source.write_text(
            "fn main() i64 { unsafe { let p = alloc(64); while (true) { "
            "let n = sys_read(0,p,64); if (n < 1) { return n; } "
            "if (sys_write(1,p,n) != n) { return 1; } } } return 2; }\n", encoding="ascii")
        for src, opt in ((fixture, []), (fixture, ["--opt"]), (small, []), (filter_source, ["--opt"])):
            assembly = check([*driver, "emit-coff-asm", src, "--target=windows-aarch64", "--safe", *opt])
            obj = check(asm_cmd, data=assembly)
            pe = check([exe], data=obj)
            assert b"PE\x00\x00\x64\xaa" == pe[64:70]
            assert pe == check([exe], data=obj), "nondeterministic bounded linker"
            check([exe], 1, obj[:-1])
            check([exe], 1, put(obj, 0, 0x8664, "<H"))
            check([exe], 1, put(obj, 0, 0xa641, "<H"))
            check([exe], 1, put(obj, 28, 0xffffffff))  # invalid section bounds
            if sys.platform == "darwin" and shutil.which("sandbox-exec"):
                deny = ["sandbox-exec", "-p", "(version 1)(allow default)(deny file-write*)"]
                assert obj == check([*deny, *asm_cmd], data=assembly)
                assert pe == check([*deny, exe], data=obj)
        print("ARM64 COFF C linkage PASS: live Zincar assembly, classic PE, rejection and deterministic output")


if __name__ == "__main__":
    main()
