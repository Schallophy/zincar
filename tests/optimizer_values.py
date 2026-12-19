"""Check shared optimizer value facts across loops, joins, and high-bit uses."""

import os
from pathlib import Path
import random
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
MASK32 = (1 << 32) - 1
WIDE_MUL = 2246822519


def source_and_oracle(path):
    rng = random.Random(0x6017)
    rows = [
        "fn probe_xor(a: i64, b: i64) i64 { return ((a & 255) ^ (b & 255)) & 2; }",
        f"fn only_low(a: i64) i64 {{ return (a * {WIDE_MUL}) & {MASK32}; }}",
        f"fn also_high(a: i64) i64 {{ let p = a * {WIDE_MUL}; "
        f"return (p & {MASK32}) + ((p >> 32) & 65535); }}",
        f"fn multi_def(a: i64, b: i64) i64 {{ var p = a * {WIDE_MUL}; "
        "if (b != 0) { p = (a + 1) * 2654435761; } "
        f"return p & {MASK32}; }}",
        "fn alias_probe(a: i64, b: i64, flag: i64) i64 { "
        "var src = a; let saved = src; "
        "if (flag != 0) { src = b; } "
        "return saved * 17 + src; }",
    ]
    calls = []
    for i in range(12):
        mask = rng.choice((31, 255, 1023, 65535))
        filter_mask = rng.randrange(1, mask + 1)
        high = 1 << rng.randrange(34, 46)
        multiplier = rng.randrange(7, 210)
        runs = rng.randrange(5, 13)
        shift = rng.randrange(1, 6)
        name = f"cfg_probe_{i}"
        rows.extend((
            f"fn {name}(a: i64, b: i64) i64 {{",
            f"    var carry = a & {mask};",
            "    var stamp = 0; var j = 0;",
            f"    while (j < {runs}) {{",
            f"        let peer = (a + j * {multiplier}) & {mask};",
            "        if (((b + j) & 1) == 0) {",
            f"            carry = ((carry ^ peer) & {filter_mask}) | (peer & 3);",
            "        } else {",
            f"            carry = (carry ^ peer) & {filter_mask};",
            f"            if (((j ^ b) & 2) != 0) {{ carry = carry | {high}; }}",
            "        }",
            f"        stamp = (stamp + ((carry >> {shift}) & 255)) & 65535;",
            "        j = j + 1;",
            "    }",
            "    return stamp + ((carry >> 32) & 65535);",
            "}",
        ))
        for a, b in [(-1, -1), (0, 0), (1, 1)] + [
            (rng.randrange(-10000, 10000), rng.randrange(-32, 32))
            for _ in range(13)
        ]:
            state = a & mask
            stamp = 0
            for j in range(runs):
                peer = (a + j * multiplier) & mask
                state = (state ^ peer) & filter_mask
                if ((b + j) & 1) == 0:
                    state |= peer & 3
                elif ((j ^ b) & 2) != 0:
                    state |= high
                stamp = (stamp + ((state >> shift) & 255)) & 65535
            calls.append((f"{name}({a}, {b})", stamp + ((state >> 32) & 65535)))
    for a in (0, 1, 127, 128, 255, 256, 65535, 65536, 1 << 24, -1, -250):
        p = a * WIDE_MUL
        calls += [
            (f"probe_xor({a}, 0)", (a & 255) & 2),
            (f"only_low({a})", p & MASK32),
            (f"also_high({a})", (p & MASK32) + ((p >> 32) & 65535)),
            (f"multi_def({a}, 0)", p & MASK32),
            (f"multi_def({a}, 1)", ((a + 1) * 2654435761) & MASK32),
            (f"alias_probe({a}, 7, 1)", a * 17 + 7),
            (f"alias_probe({a}, 7, 0)", a * 18),
        ]
    # Bounded function sizes avoid turning this into a frontend capacity test.
    names = []
    for offset in range(0, len(calls), 24):
        name = f"checks_{offset}"
        names.append(name)
        rows.append(f"fn {name}() bool {{")
        rows.extend(f"    if ({call} != {expected}) {{ return false; }}"
                    for call, expected in calls[offset:offset+24])
        rows.extend(("    return true;", "}"))
    rows.append("fn main() i64 {")
    rows.extend(f"    if (!{name}()) {{ return {i}; }}" for i, name in enumerate(names, 1))
    rows.extend(("    return 0;", "}"))
    path.write_text("\n".join(rows) + "\n", encoding="ascii")
    return len(calls)


def verify(argv, work, env):
    result = subprocess.run(argv, cwd=work, env=env, capture_output=True, timeout=45)
    if (result.returncode, result.stdout, result.stderr) != (0, b"", b""):
        raise AssertionError((argv, result.returncode, result.stdout, result.stderr))


def exercise(compiler, root, target, work, *, build, env=None):
    source = work / "optimizer_values.zcr"
    count = source_and_oracle(source)
    source_arg = source.relative_to(root) if sys.platform == "win32" else source
    for label, flags in (("default", ()), ("opt", ("--opt",))):
        name = "optimizer-values-" + label
        verify([build(name, source_arg, *flags)], work, env)
        result = subprocess.run(
            [compiler, source_arg.as_posix(), "--safe", "--emit=ir",
             "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix(), *flags],
            cwd=root, env=env, capture_output=True, timeout=90, check=True)
        if not result.stdout or result.stderr:
            raise AssertionError((name, result.stderr))
        ir = work / (name + ".ir")
        ir.write_bytes(result.stdout)
        verify([sys.executable, "-I", "-B", ROOT / "ir/interp.py", ir], work, env)
        print(f"OPTIMIZER VALUES PASS: {count} cases, native and IR {label}", flush=True)


def main():
    compiler, target = sys.argv[1:]
    windows = sys.platform == "win32"
    with TemporaryDirectory(prefix="optimizer-values-", dir=ROOT if windows else None) as directory:
        work = Path(directory).resolve()

        def build(name, source_arg, *flags):
            exe = work / (name + (".exe" if windows else ""))
            output = exe.relative_to(ROOT) if windows else exe
            cli = ROOT / "bin" / ("zincar.cmd" if windows else "zincar")
            subprocess.run([cli, "build", source_arg, "--safe",
                            "--target=" + target, *flags, "-o", output],
                           cwd=ROOT, check=True, timeout=90)
            return exe

        exercise(Path(compiler).resolve(), ROOT, target, work, build=build)


if __name__ == "__main__":
    main()
