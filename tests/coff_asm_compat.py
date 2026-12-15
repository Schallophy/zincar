"""Native Windows verification for the opt-in shared COFF assembler text."""
import os
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile


def tool(name):
    found = shutil.which(name)
    if found:
        return Path(found)
    candidate = Path(os.environ["ProgramFiles"]) / "LLVM" / "bin" / name
    if candidate.is_file():
        return candidate
    raise RuntimeError(f"Windows COFF compatibility test requires {name}")


def invoke(args, cwd, status=0):
    result = subprocess.run(args, cwd=cwd, capture_output=True)
    if result.returncode != status:
        raise AssertionError(f"{args!r}: expected {status}, got {result.returncode}: {result.stderr!r}")
    return result


def check_image(data):
    pe, = struct.unpack_from("<I", data, 0x3C)
    assert data[pe:pe + 6] == b"PE\x00\x00\x64\x86", "not Windows x86-64 PE"
    reserve, commit = struct.unpack_from("<QQ", data, pe + 24 + 72)
    assert (reserve, commit) == (3 * 1024 * 1024, 64 * 1024), (reserve, commit)
    assert b"ExitProcess\x00" in data, "image did not link a real Win32 import"


def verify(repo, compiler, assembler):
    clang, linker = tool("clang.exe"), tool("lld-link.exe")
    sdk = Path(os.environ["ProgramFiles(x86)"]) / "Windows Kits" / "10" / "Lib"
    libraries = list(sdk.glob("*/um/x64/kernel32.lib"))
    if not libraries:
        raise RuntimeError("Windows SDK kernel32.lib was not found")
    kernel = max(libraries, key=lambda p: tuple(map(int, p.parents[2].name.split("."))))
    with tempfile.TemporaryDirectory(prefix="zincar-coff-") as tmp:
        work = Path(tmp)
        (work / "compute.zcr").write_bytes(b"fn main() i64 { return 6 * 7; }\n")
        for name, source, cwd, status, stdout in (
            ("compute", "compute.zcr", work, 42, b""),
            ("hello", "examples/hello.zcr", repo, 0,
             b'hello, zincar\n1 + 1 = 2\nzcr_strlen("abcd") = 4\n'),
        ):
            target = "--target=windows-x86_64"
            command = [compiler, source, target, "--stack=3MiB"]
            shared = work / f"{name}.s"
            shared.write_bytes(invoke([*command, "--emit=coff-asm"], cwd).stdout)
            assert b".intel_syntax noprefix" in shared.read_bytes()
            assert b"call qword ptr [rip + __imp_ExitProcess]" in shared.read_bytes()
            legacy = work / "legacy.cas"
            legacy.write_bytes(invoke(command, cwd).stdout)
            direct = work / f"{name}-native.exe"
            native = invoke([assembler, shared.name, target], work).stdout
            assert native == invoke([assembler, legacy.name, target], work).stdout
            direct.write_bytes(native)

            obj = work / f"{name}.obj"
            invoke([clang, "--target=x86_64-pc-windows-msvc", "-c", shared, "-o", obj], work)
            assert b"__imp_ExitProcess\x00" in obj.read_bytes(), "object has no import symbol"
            linked = work / f"{name}-external.exe"
            missing = subprocess.run(
                [linker, "/entry:_start", "/subsystem:console", "/nodefaultlib", obj,
                 f"/out:{linked}"], cwd=work, capture_output=True)
            diagnostic = missing.stdout + missing.stderr
            assert missing.returncode and b"undefined symbol" in diagnostic
            assert b"ExitProcess" in diagnostic, diagnostic
            assert not linked.exists()
            invoke([linker, "/entry:_start", "/subsystem:console", "/nodefaultlib",
                    "/stack:3145728,65536", f"/out:{linked}", obj, kernel], work)

            for image in (direct, linked):
                payload = image.read_bytes()
                check_image(payload)
                if name == "hello":
                    assert b"WriteFile\x00" in payload
                p = invoke([image], work, status)
                assert (p.stdout, p.stderr) == (stdout, b""), (image, p)
            print(f"Windows COFF shared assembly: {name}: both paths exit {status}", flush=True)
