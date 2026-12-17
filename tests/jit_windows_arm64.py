"""ARM64 mapped-image readiness; does not enable Zincar's public run command."""
import argparse
import os
from pathlib import Path
import runpy
import shutil
import struct
import sys
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SEED = runpy.run_path(str(ROOT / "tests/python_windows_arm64.py"))
HEADER_PROBE = """
#include <stdio.h>
#include <stdlib.h>
#include "jit_windows_arm64.h"
int main(void) {
    unsigned char *b = malloc(ARM64_JIT_CAP);
    if (!b) return 2;
    size_t n = fread(b, 1, ARM64_JIT_CAP, stdin);
    arm64_jit_image im;
    int ok = !ferror(stdin) && feof(stdin) && arm64_jit_inspect(b, n, &im);
    free(b);
    return !ok;
}
"""


def check(args, code=0, stdin=None):
    p = subprocess.run(args, input=stdin, capture_output=True, timeout=120, cwd=ROOT)
    assert p.returncode == code, (p.args, p.returncode, p.stdout, p.stderr)
    return p


def put(data, offset, value, fmt="<I"):
    image = bytearray(data)
    struct.pack_into(fmt, image, offset, value)
    return bytes(image)


def native_probe(scratch, image, baseline, command):
    SEED["assert_native_windows"]()
    exe = scratch / "runner.exe"
    check([command, "--target=aarch64-pc-windows-msvc", "-fuse-ld=lld",
           "-O2", "-Wall", "-Wextra", "-Werror", "-DZINCAR_ARM64_JIT_PROBE",
           "-Xlinker", "/entry:wmainCRTStartup",
           str(ROOT / "tools/jit_windows.c"), "-o", str(exe)])
    SEED["check_pe"](exe.read_bytes())
    sample = scratch / "数据 α.bin"
    sample.write_bytes(b"\xa1")
    payload = bytes(range(256))
    argv = [str(SEED["FIXTURE"]), "", "with space", "测试", str(sample), str(scratch / "missing.bin")]
    def execute(candidate, code):
        import msvcrt
        read, write = os.pipe()
        try:
            handle = msvcrt.get_osfhandle(read)
            os.set_handle_inheritable(handle, True)
            si = subprocess.STARTUPINFO(lpAttributeList={"handle_list": [handle]})
            with subprocess.Popen([exe, "--arm64-image-probe", str(handle), *argv],
                                  startupinfo=si, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, cwd=scratch) as child:
                os.close(read)
                read = None
                with os.fdopen(write, "wb") as pipe:
                    write = None
                    pipe.write(candidate)
                stdout, stderr = child.communicate(payload, timeout=40)
                assert child.returncode == code, (child.returncode, stdout, stderr)
                return stdout, stderr
        finally:
            if read is not None:
                os.close(read)
            if write is not None:
                os.close(write)

    for candidate in (baseline, image):
        assert execute(candidate, 42) == (payload, b"arm64 ready")
    bad = put(image, struct.unpack_from("<I", image, 60)[0] + 4, 0x8664, "<H")
    assert b"unexpected Zincar ARM64 PE" in execute(bad, 1)[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--native", action="store_true", help="run in an actual native ARM64 Windows process")
    parser.add_argument("--cc", default=shutil.which("clang"))
    args = parser.parse_args()
    assert args.cc, "Clang is required for the local structural probe"
    with tempfile.TemporaryDirectory(prefix="zincar ARM64 JIT ") as tmp:
        scratch = Path(tmp)
        baseline = SEED["build"](SEED["FIXTURE"], SEED["TARGET"], "-o", "-").stdout
        empty = scratch / "empty.zcr"
        empty.write_text("fn main() { return 0; }\n", encoding="ascii")
        producer = [sys.executable, "-B", "-c",
                    "from cc.windows_aarch64_jit import compile_image; import sys; "
                    "sys.stdout.buffer.write(compile_image(sys.stdin.read()))"]
        asm = SEED["build"](SEED["FIXTURE"], SEED["TARGET"], "--emit=asm").stdout
        small = SEED["build"](empty, SEED["TARGET"], "--emit=asm").stdout
        image = check(producer, stdin=asm).stdout
        no_data = check(producer, stdin=small).stdout
        assert image == check(producer, stdin=asm).stdout
        sandbox = shutil.which("sandbox-exec")
        if sys.platform == "darwin" and sandbox:
            denied = [sandbox, "-p", "(version 1)(allow default)(deny file-write*)"]
            assert image == check([*denied, *producer], stdin=asm).stdout
            print("ARM64 COFF producer passed with file writes denied")
        if args.native:
            native_probe(scratch, image, baseline, args.cc)
        else:
            c, exe = scratch / "validate.c", scratch / "validate"
            c.write_text(HEADER_PROBE, encoding="ascii")
            check([args.cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-I", ROOT / "tools", c, "-o", exe])
            check([exe], stdin=image)
            check([exe], stdin=baseline)
            check([exe], stdin=no_data)
            pe, = struct.unpack_from("<I", image, 60)
            opt = pe + 24
            for altered in (
                image[:511], image[:-1], image + b"trailing",
                put(image, pe + 4, 0x8664, "<H"),  # x64
                put(image, pe + 4, 0xa641, "<H"),  # ARM64EC
                put(image, opt + 16, 0x4000),  # data is not executable
                put(image, opt + 112 + 3 * 8 + 4, 7),  # malformed unwind length
                put(image, opt + 112 + 5 * 8, 0x3000),  # unsupported base relocation
                put(image, opt + 112 + 9 * 8, 0x3000),  # unsupported TLS
            ):
                check([exe], 1, altered)
    print("WINDOWS ARM64 JIT " + ("native image execution PASS" if args.native else "structure PASS (not execution)"))


if __name__ == "__main__":
    main()
