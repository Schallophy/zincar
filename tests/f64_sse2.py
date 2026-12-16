"""Verify the bundled SSE2 encodings and execute an ordinary Linux fixture."""
import os
from pathlib import Path
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ASM = ROOT / ".build/test/zincar-as"
SRC = ROOT / "tests/fixtures/f64/sse2.s"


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


with tempfile.TemporaryDirectory(prefix="zincar-sse-") as tmp:
    work = Path(tmp)
    inst = ("movq", "cvtsi2sd", "cvttsd2si", "addsd", "subsd", "mulsd", "divsd",
            "ucomisd", "sete", "setp", "setnp")
    encoding = work / "encoding.s"
    encoding.write_text(".intel_syntax noprefix\n.text\n.globl _start\n_start:\n" +
                        "".join(line + "\n" for line in SRC.read_text().splitlines()
                                if line.strip() and line.split()[0] in inst))
    run(["as", "--64", encoding, "-o", work / "ref.o"])
    run(["objcopy", "-O", "binary", "-j", ".text", work / "ref.o", work / "ref.text"])
    ref = (work / "ref.text").read_bytes()
    image = run([ASM, SRC, "--target=linux-x86_64"])
    binary = run([ASM, encoding, "--target=linux-x86_64"])
    assert entry_bytes(binary, len(ref)) == ref
    path = work / "sse"
    path.write_bytes(image)
    os.chmod(path, 0o700)
    result = subprocess.run([path], capture_output=True)
    assert (result.returncode, result.stdout, result.stderr) == (41, b"", b""), result
    bad = work / "bad.s"
    bad.write_text("_start:\n    addsd xmm16, xmm0\n")
    result = subprocess.run([ASM, bad, "--target=linux-x86_64"], capture_output=True)
    assert result.returncode != 0 and not result.stdout
print("Bundled SSE2 matches GNU as and returns the expected native result")
