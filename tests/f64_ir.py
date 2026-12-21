"""Private Linux f64 typed IR bring-up; not Zincar source-language acceptance."""
import os
import struct
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CLANG = os.environ.get("CLANG", "clang")


def run(*args):
    p = subprocess.run(args, cwd=ROOT, capture_output=True)
    assert p.returncode == 0, p
    return p.stdout


def bits(x):
    return struct.unpack("<q", struct.pack("<d", x))[0]


def fixture():
    lines = [
        "fn main(p0, p1):", "ENTRY:", "t0 = load[p1 + 0]",
        "t1 = t0 * 32768", f"t2 = {bits(1.5)}", "t3 = 0", "jmp LOOP",
        "LOOP:", "t4 = t3 < t1", "br t4, STEP, VERIFY",
        "STEP:", f"t2 = t2 f64.add {bits(0.25)}", "t3 = t3 + 1", "jmp LOOP", "VERIFY:",
    ]
    n = 32
    checks = []
    def op(a, mnemonic, b, expected):
        nonlocal n
        lines.extend([f"t{n} = {a} f64.{mnemonic} {b}", f"t{n+1} = t{n} == {expected}"])
        checks.append(n + 1)
        n += 2

    op("t2", "eq", bits(3 * 8192 + 1.5), 1)
    op(bits(3.0), "mul", bits(0.5), bits(1.5))
    op(bits(7.5), "div", bits(2.5), bits(3.0))
    op(bits(7.5), "sub", bits(2.5), bits(5.0))
    op(bits(-0.0), "eq", bits(0.0), 1)
    op(bits(-0.0), "div", bits(2.0), bits(-0.0))
    op(bits(1.0), "div", bits(-0.0), bits(float("-inf")))
    op(bits(5e-324), "add", bits(5e-324), bits(1e-323))
    for cmp in ("eq", "lt", "le", "gt", "ge", "ne"):
        op(0x7ff8000000000142, cmp, bits(0.0), int(cmp == "ne"))
        op(bits(0.0), cmp, 0x7ff8000000000142, int(cmp == "ne"))
    for cmp in ("lt", "le", "gt", "ge"):
        op(bits(-3.0), cmp, bits(-2.0), int(cmp in ("lt", "le")))
        op(bits(-2.0), cmp, bits(-3.0), int(cmp in ("gt", "ge")))
    lines.extend([
        f"t{n} = {bits(1 + 2**-27)} f64.mul {bits(1 - 2**-27)}",
        f"t{n+1} = t{n} f64.add {bits(-1.0)}", f"t{n+2} = t{n+1} == 0",
    ])
    checks.append(n+2)
    n += 3
    lines.append(f"t{n} = 1")
    for check in checks:
        lines.append(f"t{n} = t{n} & t{check}")
    lines.extend([f"br t{n}, OK, NO", "OK:", "ret 42", "NO:", "ret 1"])
    return "\n".join(lines) + "\n"


with tempfile.TemporaryDirectory(prefix="zincar-f64-ir-") as d:
    work = Path(d)
    driver = work / "asmprint"
    run(ROOT / "bin/zincar", "build", ROOT / "compiler/asmprint.zcr", "--raw", "--stack=compiler",
        "--module-source", ROOT / "compiler/stack_model.zcr",
        "--module-source", ROOT / "compiler/stack.zcr", "-o", driver)
    sample = work / "sample.ir"
    sample.write_text(fixture())
    cas = work / "sample.cas"
    cas.write_bytes(run(driver, sample))
    native = work / "native"
    native.write_bytes(run(ROOT / ".build/zincar-as", cas, "--target=linux-x86_64"))
    native.chmod(0o700)
    ir = work / "sample.ll"
    ir.write_bytes(run(driver, sample, "--backend=llvm"))
    for optimizer in ("-O0", "-O2"):
        llvm = work / "llvm"
        run(CLANG, optimizer, ir, "-o", llvm)
        for exe in (native, llvm):
            proc = subprocess.run([exe, "one", "two"], capture_output=True, timeout=30)
            assert (proc.returncode, proc.stdout, proc.stderr) == (42, b"", b""), proc
print("Typed f64 IR native bundled SSE2 and LLVM O0/O2: runtime loop and IEEE checks PASS")
