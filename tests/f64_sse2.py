"""Verify the bundled SSE2 encodings and execute ordinary Linux fixtures."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ASM = ROOT / ".build/test/zincar-as"
F64_SRC = ROOT / "tests/fixtures/f64/sse2.s"
F32_SRC = ROOT / "tests/fixtures/f32/sse.s"


def run(args, **kw):
    return subprocess.run(args, check=True, capture_output=True, **kw).stdout


def entry_bytes(image, size):
    entry, phoff = struct.unpack_from("<QQ", image, 24)
    entsize, count = struct.unpack_from("<HH", image, 54)
    for i in range(count):
        kind, flags, off, vaddr, _, filesz = struct.unpack_from(
            "<IIQQQQ", image, phoff + i * entsize)
        if kind == 1 and flags & 1 and vaddr <= entry < vaddr + filesz:
            at = off + entry - vaddr
            return image[at:at + size]
    raise AssertionError("no executable ELF entry segment")


def check_fixture(work, label, src, inst, expected):
    encoding = work / (label + "-encoding.s")
    encoding.write_text(".intel_syntax noprefix\n.text\n.globl _start\n_start:\n" +
                        "".join(line + "\n" for line in src.read_text().splitlines()
                                if line.strip() and line.split()[0] in inst))
    run(["as", "--64", encoding, "-o", work / (label + "-ref.o")])
    run(["objcopy", "-O", "binary", "-j", ".text", work / (label + "-ref.o"),
         work / (label + "-ref.text")])
    ref = (work / (label + "-ref.text")).read_bytes()
    image = run([ASM, src, "--target=linux-x86_64"])
    binary = run([ASM, encoding, "--target=linux-x86_64"])
    assert entry_bytes(binary, len(ref)) == ref, label
    path = work / label
    path.write_bytes(image)
    os.chmod(path, 0o700)
    result = subprocess.run([path], capture_output=True)
    assert (result.returncode, result.stdout, result.stderr) == (expected, b"", b""), (label, result)


with tempfile.TemporaryDirectory(prefix="zincar-sse-") as tmp:
    work = Path(tmp)
    check_fixture(
        work, "sse2-f64", F64_SRC,
        ("movq", "cvtsi2sd", "cvttsd2si", "addsd", "subsd", "mulsd", "divsd",
         "ucomisd", "sete", "setp", "setnp"), 41)
    check_fixture(
        work, "sse-f32", F32_SRC,
        ("movd", "cvtsi2ss", "cvttss2si", "addss", "subss", "mulss", "divss",
         "ucomiss", "cvtss2sd", "cvtsd2ss", "sete", "setp", "setnp"), 41)
    bad = work / "bad.s"
    bad.write_text("_start:\n    addsd xmm16, xmm0\n")
    result = subprocess.run([ASM, bad, "--target=linux-x86_64"], capture_output=True)
    assert result.returncode != 0 and not result.stdout
print("Bundled SSE/SSE2 matches GNU as and returns the expected native result")
