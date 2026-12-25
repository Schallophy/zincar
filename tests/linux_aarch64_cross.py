#!/usr/bin/env python3
"""Build Linux AArch64 native-code samples, or execute this artifact set on Linux ARM64."""

import argparse
import hashlib
import json
import os
import platform
import runpy
import struct
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"
FIXTURE = ROOT / "tests/fixtures/linux-aarch64-cross.zcr"
TARGET = "--target=linux-aarch64"
NAMES = ("plain", "opt", "zincar1", "zincar-as", "mkexe")


def run(*args, **kwargs):
    return subprocess.check_output(args, cwd=ROOT, timeout=180, **kwargs)


def elf(path):
    code = path.read_bytes()
    assert code[:7] == b"\x7fELF\x02\x01\x01"
    assert struct.unpack_from("<HHI", code, 16) == (2, 183, 1)
    entry, phoff = struct.unpack_from("<QQ", code, 24)
    phsize, phnum = struct.unpack_from("<HH", code, 54)
    assert phsize == 56
    sections = []
    stack = None
    for i in range(phnum):
        kind, flags, offset, va, _, filesz, memsz, alignment = struct.unpack_from(
            "<IIQQQQQQ", code, phoff + phsize * i)
        if kind == 1:
            assert filesz <= memsz and offset + filesz <= len(code)
            assert alignment == 65536 and offset % alignment == va % alignment
            sections.append((flags, va, memsz))
        elif kind == 0x6474E551:
            stack = flags
        else:
            raise AssertionError(f"unexpected ELF program header {kind}")
    assert stack == 6 and [s[0] for s in sections] in ([5], [5, 6])
    _, address, size = sections[0]
    assert address <= entry < address + size
    if len(sections) == 2:
        assert ((address + size + 65535) & -65536) <= sections[1][1]
    return code


def digest(data):
    return hashlib.sha256(data).hexdigest()


def hashes(directory):
    result = {name: digest(elf(directory / name)) for name in NAMES}
    result["opt.s"] = digest((directory / "opt.s").read_bytes())
    return result


def same_bytes(label, actual, expected):
    print(f"{label}: actual {len(actual)} B sha256={digest(actual)}, "
          f"expected {len(expected)} B sha256={digest(expected)}", flush=True)
    if actual == expected:
        return
    offset = next((i for i, (a, b) in enumerate(zip(actual, expected)) if a != b),
                  min(len(actual), len(expected)))
    lo, hi = max(0, offset - 8), offset + 9
    raise AssertionError(f"{label}: first difference at byte offset {offset} "
                         f"(actual {actual[lo:hi].hex()}, expected {expected[lo:hi].hex()})")


def package(directory):
    directory.mkdir(parents=True, exist_ok=False)
    for name, flags in (("plain", ("--no-opt",)), ("opt", ("--opt",))):
        run(CLI, "build", FIXTURE, TARGET, "--safe", *flags, "-o", directory / name)
        text = run(CLI, "emit-elf-asm", FIXTURE, TARGET, "--safe", *flags)
        assert b"svc #0\n" in text and b"@PAGE" not in text and b":lo12:" in text
        if name == "opt":
            (directory / "opt.s").write_bytes(text)
    modules = run(sys.executable, "-I", "-B", "tools/tool_policy.py",
                  "--live-main-module-args").decode("ascii").splitlines()
    as_modules = run(sys.executable, "-I", "-B", "tools/tool_policy.py",
                     "--live-as-module-args").decode("ascii").splitlines()
    for name, source in (("zincar1", "compiler/main.zcr"),
                         ("zincar-as", "compiler/as.zcr"), ("mkexe", "tools/mkexe.zcr")):
        extra = (modules if source == "compiler/main.zcr" else
                 as_modules if source == "compiler/as.zcr" else ())
        run(CLI, "build", source, TARGET, "--raw", "--stack=compiler", *extra, "-o", directory / name)

    # Match the generated getcwd instruction to its actual on-disk opcode.
    # Earlier the register-only decoder encoded this as an unallocated word.
    mkexe = elf(directory / "mkexe")
    entry = struct.unpack_from("<Q", mkexe, 24)[0]
    base = struct.unpack_from("<Q", mkexe, 80)[0]
    mkasm = run(CLI, "emit-elf-asm", "tools/mkexe.zcr", TARGET, "--raw", "--stack=compiler")
    instructions = [line for row in mkasm.split(b".data\n", 1)[0].splitlines()
                    if (line := row.strip()) and not line.startswith(b".") and not line.endswith(b":")]
    matches = [i for i, line in enumerate(instructions) if line == b"cmp x1, #1024"]
    assert matches, "mkexe no longer exercises the AArch64 getcwd immediate comparison"
    for i in matches:
        offset = entry - base + 4 * i
        opcode = struct.unpack_from("<I", mkexe, offset)[0]
        assert opcode == 0xF110003F, f"getcwd cmp at ELF offset {offset:#x}: invalid {opcode:#010x}"

    denied = subprocess.run((CLI, "run", FIXTURE, TARGET, "--native"), cwd=ROOT,
                            capture_output=True, timeout=60)
    assert denied.returncode == 2 and b"cross output" in denied.stderr
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp) / "unimplemented.zcr"
        source.write_text("fn main() i64 { unsafe { return sys_monotonic_ns(); } }\n")
        denied = subprocess.run((CLI, "build", source, TARGET, "-o", Path(tmp) / "bad"),
                                cwd=ROOT, capture_output=True, timeout=60)
        assert denied.returncode != 0 and b"monotonic_ns is not supported" in denied.stderr
        assert not (Path(tmp) / "bad").exists()

    (directory / "manifest.json").write_text(json.dumps(hashes(directory), sort_keys=True))
    jit = runpy.run_path(str(ROOT / "tools/jit_linux.py"))
    jit["write_manifest"](ROOT, directory, "linux-aarch64")
    print("Linux AArch64 cross-build PASS (ELF only; native execution is a separate test)")


def launch(binary, work, payload):
    binary.chmod(0o755)
    filename = "\u8f93\u5165 file"
    data = b"\0\xff\r\nZ"
    (work / filename).write_bytes(data)
    run_env = os.environ.copy()
    result = subprocess.run((binary, "--a \u4e2d\u6587", "", filename), cwd=work,
                            input=payload, capture_output=True, timeout=30, env=run_env)
    assert (result.returncode, result.stdout, result.stderr) == (
        42, data + "--a \u4e2d\u6587".encode() + payload, b"stderr\n"
    ), (result.returncode, result.stdout[:80], result.stderr)


def execute(directory):
    assert platform.system() == "Linux" and platform.machine() == "aarch64", platform.uname()
    assert hashes(directory) == json.loads((directory / "manifest.json").read_text())
    compiler, assembler, mkexe = (directory / name for name in NAMES[-3:])
    for tool in (compiler, assembler, mkexe):
        tool.chmod(0o755)
    flags = (TARGET, "--safe", "--opt")
    lib = "--stdlib-root=" + str(ROOT / "lib")
    payload = bytes(range(256)) * 81
    with tempfile.TemporaryDirectory() as tmp:
        work = Path(tmp)
        launch(directory / "plain", work, payload)
        launch(directory / "opt", work, payload)
        # Match the public launcher/mkexe source identity contract. Without
        # this option, a direct compiler invocation embeds absolute paths in
        # diagnostics (and emits different write lengths and ELF bytes).
        text = run(compiler, FIXTURE, "--emit=elf-asm", lib,
                   "--source-cwd=" + str(ROOT), *flags)
        same_bytes("native vs cross-host assembly", text, (directory / "opt.s").read_bytes())
        streamed = work / "streamed"
        streamed.write_bytes(run(assembler, "--stdin", TARGET, input=text))
        asm = work / "native.s"
        asm.write_bytes(text)
        same_bytes("native assembler stdin vs file", streamed.read_bytes(), run(assembler, asm, TARGET))
        same_bytes("native vs cross-host ELF", elf(streamed), elf(directory / "opt"))
        launch(streamed, work, payload)
        built = work / "rebuilt"
        run(mkexe, compiler, assembler, TARGET.split("=", 1)[1], FIXTURE, built, lib, "--safe", "--opt")
        same_bytes("native mkexe vs direct native pipeline", elf(built), elf(streamed))
        launch(built, work, payload)
    print("Linux AArch64 cross-build PASS (native binaries and cross-built toolchain)")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("package", "execute"))
    parser.add_argument("directory", type=Path)
    args = parser.parse_args()
    (package if args.action == "package" else execute)(args.directory.resolve())
