"""Check i64 arithmetic against Python's unbounded integers."""
import operator
import os
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
MIN, MAX = -(1 << 63), (1 << 63) - 1
OPS = (("add", operator.add), ("sub", operator.sub), ("mul", operator.mul))


def pairs():
    # Include both sides of the last positive square that fits in i64.
    edges = (MIN, MIN+1, -3037000500, -3037000499, -2, -1, 0, 1, 2,
             3037000499, 3037000500, MAX-1, MAX)
    yield from ((a, b) for a in edges for b in edges)
    rng = random.Random(0x5A1C)
    for _ in range(16):
        a, b = rng.randrange(MIN, MAX+1), rng.randrange(MIN, MAX+1)
        yield a, b
        # Full-width random products almost always overflow; vary operand
        # sizes as well to exercise both sides of the guard.
        yield a, rng.randrange(-3, 4)
        yield rng.randrange(-2**32, 2**32), rng.randrange(-2**32, 2**32)


def literal(n):
    return "(-9223372036854775807 - 1)" if n == MIN else str(n)


def make_source(path, root):
    module = Path(os.path.relpath(root / "lib/checked_int.zcr", path.parent)).as_posix()
    rows = ['import "std:option";', f'import "{module}";']
    for name, _ in OPS:
        rows += [
            f"fn check_{name}(a: i64, b: i64, fits: bool, wrap: i64) bool {{",
            f"    let value = checked_int::checked_{name}_i64(a, b);",
            f"    if (checked_int::wrapping_{name}_i64(a, b) != wrap) {{ return false; }}",
            "    if (option::is_some(value) != fits) { return false; }",
            "    return !fits || option::get_or(value, ~wrap) == wrap;",
            "}",
        ]
    cases = list(pairs())
    # Keep each generated function small; v0 backends and IR modes all
    # exercise the same inputs and expected outputs.
    functions = []
    for name, op in OPS:
        for offset in range(0, len(cases), 32):
            fn = f"test_{name}_{offset}"
            functions.append(fn)
            rows.append(f"fn {fn}() bool {{")
            for a, b in cases[offset:offset+32]:
                n = op(a, b)
                fits = "true" if MIN <= n <= MAX else "false"
                wrap = (n - MIN) % (1 << 64) + MIN
                rows.append(f"    if (!check_{name}({literal(a)}, {literal(b)}, {fits}, {literal(wrap)})) {{ return false; }}")
            rows.extend(("    return true;", "}"))
    rows.append("fn main() i64 {")
    for i, fn in enumerate(functions, 1):
        rows.append(f"    if (!{fn}()) {{ return {i}; }}")
    rows.extend(("    return 0;", "}"))
    path.write_text("\n".join(rows) + "\n", encoding="ascii")
    return len(cases)


def verify(argv, work, env):
    p = subprocess.run(argv, cwd=work, env=env, capture_output=True, timeout=30)
    if (p.returncode, p.stdout, p.stderr) != (0, b"", b""):
        raise AssertionError((argv, p.returncode, p.stdout, p.stderr))


def exercise(compiler, root, target, work, *, build, env=None):
    source = work / "checked_arithmetic.zcr"
    count = make_source(source, root)
    for suffix, flags in (("default", ()), ("opt", ("--opt",))):
        name = "checked-arithmetic-" + suffix
        source_arg = source.relative_to(root) if sys.platform == "win32" else source
        verify([build(name, source_arg, *flags)], work, env)
        ir = work / (name + ".ir")
        p = subprocess.run(
            [compiler, source_arg.as_posix(), "--safe", "--emit=ir", "--target=" + target,
             "--stdlib-root=" + (root / "lib").as_posix(), *flags],
            cwd=root, env=env, capture_output=True, timeout=90, check=True)
        if p.stderr or not p.stdout:
            raise AssertionError((name, "IR emission", p.stderr))
        ir.write_bytes(p.stdout)
        verify([sys.executable, "-I", "-B", ROOT / "ir/interp.py", ir], work, env)
        print(f"CHECKED I64 PASS: {count} pairs x 3 operations, native and IR {suffix}", flush=True)


def main():
    compiler, target = sys.argv[1:]
    windows = sys.platform == "win32"
    with TemporaryDirectory(prefix="checked i64 ", dir=ROOT if windows else None) as directory:
        work = Path(directory).resolve()

        def build(name, source, *flags):
            exe = work / (name + (".exe" if windows else ""))
            output = exe.relative_to(ROOT) if windows else exe
            cli = ROOT / "bin" / ("zincar.cmd" if windows else "zincar")
            subprocess.run([cli, "build", source, "--safe",
                            "--target=" + target, *flags, "-o", output],
                           cwd=ROOT, check=True, timeout=90)
            return exe

        exercise(Path(compiler).resolve(), ROOT, target, work, build=build)


if __name__ == "__main__":
    main()
