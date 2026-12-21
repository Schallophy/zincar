"""Private Linux f64/f32 typed IR bring-up; not Zincar source-language acceptance."""
import os
import struct
import subprocess
import sys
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


def f32_fixture():
    lines = ["fn main():", "ENTRY:"]
    n = 0
    checks = []
    def op(a, mnemonic, b, expected):
        nonlocal n
        lines.extend([f"t{n} = {a} f32.{mnemonic} {b}", f"t{n+1} = t{n} == {expected}"])
        checks.append(n + 1)
        n += 2

    # Normal arithmetic with exact binary32 results.
    op(1069547520, "add", 1048576000, 1071644672)   # 1.5 + 0.25 = 1.75
    op(1069547520, "sub", 1048576000, 1067450368)   # 1.5 - 0.25 = 1.25
    op(1069547520, "mul", 1056964608, 1061158912)   # 1.5 * 0.5 = 0.75
    op(1089470464, "div", 1075838976, 1077936128)   # 7.5 / 2.5 = 3.0
    # Signed zero and gradual underflow.
    op(0, "eq", 2147483648, 1)                      # +0 == -0
    op(2147483648, "div", 1073741824, 2147483648)   # -0 / 2 = -0
    op(1, "add", 1, 2)                              # min subnormal + min subnormal
    op(1065353216, "div", 0, 2139095040)            # 1 / +0 = +inf
    # Comparisons including unordered NaN in both operand positions.
    for cmp in ("eq", "lt", "le", "gt", "ge", "ne"):
        op(2143363909, cmp, 1065353216, int(cmp == "ne"))
        op(1065353216, cmp, 2143363909, int(cmp == "ne"))
    op(1065353216, "lt", 1073741824, 1)
    op(1065353216, "le", 1065353216, 1)
    op(1073741824, "gt", 1065353216, 1)
    op(1065353216, "ge", 1065353216, 1)
    # Conversions.
    op(21, "i64", 0, 1101529088)                    # 21 -> 21.0f
    op(-5, "i64", 0, 3231711232)                    # -5 -> -5.0f
    op(3227516928, "to_i64.in_range", 0, -3)        # -3.5 -> -3
    op(4591870180066957722, "from_f64", 0, 1036831949)  # 0.1 double -> f32
    lines.extend([
        f"t{n} = 1056964608 f64.from_f32 0",
        f"t{n+1} = t{n} == 4602678819172646912",     # 0.5f -> 0.5 double
    ])
    checks.append(n + 1)
    n += 2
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
    for label, text, check_interp in (("f64", fixture(), False), ("f32", f32_fixture(), True)):
        sample = work / (label + ".ir")
        sample.write_text(text)
        cas = work / (label + ".cas")
        cas.write_bytes(run(driver, sample))
        native = work / (label + "-native")
        native.write_bytes(run(ROOT / ".build/zincar-as", cas, "--target=linux-x86_64"))
        native.chmod(0o700)
        ir = work / (label + ".ll")
        ir.write_bytes(run(driver, sample, "--backend=llvm"))
        runners = [native]
        for optimizer in ("-O0", "-O2"):
            llvm = work / (label + "-llvm-" + optimizer)
            run(CLANG, optimizer, ir, "-o", llvm)
            runners.append(llvm)
        if check_interp:
            p = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "ir/interp.py"), str(sample)],
                               capture_output=True, timeout=30)
            assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), (label, p)
        for exe in runners:
            proc = subprocess.run([exe, "one", "two"], capture_output=True, timeout=30)
            assert (proc.returncode, proc.stdout, proc.stderr) == (42, b"", b""), (label, proc)
print("Typed f64/f32 IR native bundled SSE/SSE2, LLVM O0/O2 and f32 interpreter: runtime loop and IEEE checks PASS")
