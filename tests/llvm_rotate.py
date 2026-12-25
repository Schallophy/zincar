"""Check LLVM rotate selection and execute the same input with and without --opt."""
import argparse
import platform
import re
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
MASK = (1 << 32) - 1
LOWER_MASK = (1 << 31) - 1
TARGETS = {
    ("linux", "x86_64"): "linux-x86_64",
    ("darwin", "arm64"): "macos-aarch64",
    ("darwin", "x86_64"): "macos-x86_64",
}


def run(args):
    p = subprocess.run(args, cwd=ROOT, capture_output=True, timeout=120)
    if p.returncode != 0:
        raise AssertionError((args, p.returncode, p.stdout[:1000], p.stderr))
    return p.stdout.decode()


def signed(n):
    return (n + (1 << 63)) % (1 << 64) - (1 << 63)


def fixture():
    ir = []
    values = [0, 1, 1 << 31, MASK, 0x12345678, 1 << 32, -1, -(1 << 63)]
    cases = []
    for name, n, narrow, mask, complement in (
        ("rot1", 1, True, MASK, 31),
        ("rot13", 13, True, MASK, 19),
        ("rot31", 31, True, MASK, 1),
        ("unbounded", 13, False, MASK, 19),
        ("wrong_mask", 13, True, LOWER_MASK, 19),
        ("wrong_count", 13, True, MASK, 18),
        ("zero_count", 0, True, MASK, 32),
        ("masked_count", 65, True, MASK, 31),
        ("mixed_sources", 13, True, MASK, 19),
        ("redefined", 13, True, MASK, 19),
        ("cross_block", 13, True, MASK, 19),
    ):
        a = "t0" if narrow else "p0"
        lines = [f"fn {name}(p0: i64) i64 {{"]
        if narrow:
            binding = "var" if name == "redefined" else "let"
            lines += [f"  {binding} t0 = p0 & {MASK};"]
        lines += [f"  let t1 = {a} << {n};"]
        lines += [f"  let t2 = {mask} & t1;"]
        if name == "redefined":
            lines += [f"  t0 = p0 & {LOWER_MASK};"]
        if name == "mixed_sources":
            lines += [f"  let t5 = p0 & {LOWER_MASK};"]
            a = "t5"
        lines += [f"  let t3 = {a} >> {complement};"]
        if name == "cross_block":
            lines += ["  if (p0 < 0) { return t2 | t3; }"]
        lines += ["  return t3 | t2;" if n == 31 else "  return t2 | t3;", "}", ""]
        ir.extend(lines)
        for v in values:
            src = v & MASK if narrow else v
            right = (v & LOWER_MASK) if name in ("redefined", "mixed_sources") else src
            ans = signed(((src << (n % 64)) & mask) | (right >> complement))
            cases.append((name, v, ans))
    ir.append("fn main() i64 {")
    for i, (name, v, ans) in enumerate(cases, 1):
        arg = str(v)
        if v == -(1 << 63):
            arg = "(-9223372036854775807 - 1)"
        ir.append(f"  if ({name}({arg}) != {ans}) {{ return {i}; }}")
    ir.extend(["  return 0;", "}", ""])
    return "\n".join(ir), len(cases)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--compiler", type=Path)
    parser.add_argument("--emit-only", type=Path, help="save verified .ll without running clang")
    args = parser.parse_args()
    target = TARGETS[(sys.platform, platform.machine())]
    source, cases = fixture()
    with TemporaryDirectory(prefix="llvm-rotate-") as tmp:
        src = Path(tmp) / "rotate.zcr"
        src.write_text(source)
        tool = {"linux-x86_64": "zincar1", "macos-x86_64": "zincar1.macos",
                "macos-aarch64": "zincar1.aarch64"}[target]
        compiler = (args.compiler or ROOT / ".build" / tool).resolve()
        for optimized in (False, True):
            flags = ["--opt", "--no-inline", "--no-dce"] if optimized else ["--no-opt"]
            exe = Path(tmp) / "rotate"
            if not args.emit_only:
                run([str(ROOT / "bin/zincar"), "build", str(src), "--backend=llvm",
                     "--target=" + target, "--raw", *(["--opt"] if optimized else ["--no-opt"]), "-o", str(exe)])
            ll = run([str(compiler), str(src), "--emit=llvm", "--target=" + target, *flags])
            fns = dict(re.findall(r'^define (?:internal )?i64 @"(\w+)"\([^\n]*\n(.*?)^}', ll, re.M | re.S))
            expected = {"rot1", "rot13", "rot31"} if optimized else set()
            assert len(fns) == 12, tuple(fns)
            actual = {name for name, body in fns.items() if "call i32 @llvm.fshl.i32" in body}
            assert actual == expected, (actual, expected, ll[:1500])
            assert ll.count("declare i32 @llvm.fshl.i32") == int(optimized)
            if args.emit_only:
                (args.emit_only / ("opt.ll" if optimized else "default.ll")).write_text(ll)
                continue
            run([str(exe)])
            print(f"LLVM ROTATE PASS: {'--opt' if optimized else '--no-opt'}, {cases} runtime cases")


if __name__ == "__main__":
    main()
