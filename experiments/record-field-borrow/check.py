"""Standalone executable acceptance for the proposed record field loan."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
BEFORE = "mutable borrow requires a named local record owner"
SCHEMA = (
    "struct S { x: i64 }\n"
    "struct Branch { inner: S }\n"
    "struct Box { left: S, right: Branch }\n"
    "fn bump(s: mut S, n: i64) i64 { s.x = s.x + n; return s.x; }\n"
    "fn pair(a: mut S, b: mut S) i64 { return bump(mut a, 1) + bump(mut b, 2); }\n"
    "fn before(n: i64, s: mut S) i64 { return bump(mut s, n); }\n"
    "fn wide(a: mut Box, b: mut S) i64 { return a.left.x + b.x; }\n"
    "fn wide_rev(a: mut S, b: mut Box) i64 { return a.x + b.left.x; }\n"
    "fn middle(a: mut Branch, b: mut S) i64 { return a.inner.x + b.x; }\n"
)
VALUE = "Box { left: S { x: 19 }, right: Branch { inner: S { x: 20 } } }"
LOCAL = f"var p = {VALUE};"
CONTROL = "fn main() i64 { var a = S { x: 19 }; var b = S { x: 20 }; return pair(mut a, mut b); }"


def make(expr, setup=LOCAL):
    return f"fn main() i64 {{ {setup} return {expr}; }}\n"


# Each proposal-positive source should be rejected by the baseline for the
# projection specifically. Once implemented, these must execute, not just check.
PROJECTIONS = (
    ("siblings", make("pair(mut p.left, mut p.right.inner)"), 42),
    ("read-before", make("before(p.left.x, mut p.left)"), 38),
)

# These pins are for the target contract. Baseline mode deliberately does not
# claim it can distinguish overlap from an unsupported projection.
TARGET_REJECTIONS = (
    ("duplicate-leaf", make("pair(mut p.left, mut p.left)"), "overlap"),
    ("root-then-child", make("wide(mut p, mut p.left)"), "overlap"),
    ("child-then-root", make("wide_rev(mut p.left, mut p)"), "overlap"),
    ("ancestor-field", make("middle(mut p.right, mut p.right.inner)"), "overlap"),
    ("readonly-root", make("bump(mut p.left, 1)", f"let p = {VALUE};"), "read-only"),
    ("later-overlapping-read", make("bump(mut p.left, p.left.x)"), "borrowed"),
    ("later-sibling-read", make("bump(mut p.left, p.right.inner.x)"), "borrowed"),
    ("nested-argument-overlap", make("bump(mut p.left, bump(mut p.left, 1))"), "overlap"),
    ("projection-of-borrowed-root",
     "fn loan(p: mut Box) i64 { return bump(mut p.left, 4); }\n"
     + make("loan(mut p)"), "borrowed"),
    ("no-escape", make("0", LOCAL + " let alias = mut p.left;"), "only valid as a direct argument"),
)


def run(args):
    return subprocess.run(args, cwd=ROOT, capture_output=True, timeout=60)


def emit(compiler, source, flags):
    # The native Windows front end consumes forward-slash source paths when
    # invoked directly, unlike the public launcher, which normalizes them.
    return run([str(compiler), source.as_posix(), "--emit=ir", "--safe",
                "--stdlib-root=" + (ROOT / "lib").as_posix(), *flags])


def fail(compiler, source, flags, diagnostic):
    result = emit(compiler, source, flags)
    assert result.returncode == 1 and not result.stdout and (
        diagnostic.encode() in result.stderr
    ), (source.name, flags, result.returncode, result.stderr)


def execute(compiler, source, flags, code, work):
    result = emit(compiler, source, flags)
    assert result.returncode == 0 and not result.stderr, (
        source.name, flags, result.returncode, result.stderr)
    path = work / (source.stem + ".ir")
    path.write_bytes(result.stdout)
    interp = run([sys.executable, "-B", "-m", "ir.interp", str(path)])
    assert (interp.returncode, interp.stdout, interp.stderr) == (code, b"", b""), (
        source.name, flags, interp.returncode, interp.stdout, interp.stderr)


def write(work, name, body):
    p = work / (name + ".zcr")
    p.write_text(SCHEMA + body, encoding="utf-8")
    return p


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--compiler", type=Path, required=True)
    p.add_argument("--phase", choices=("baseline", "target"), default="target")
    options = p.parse_args()
    compiler = options.compiler.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="zincar-field-loans-") as directory:
        work = Path(directory)
        target = ROOT / "tests/fixtures/borrow-fields.zcr"
        projections = [(write(work, name, body), code) for name, body, code in PROJECTIONS]
        controls = write(work, "whole-record-control", CONTROL)
        for flags in ((), ("--opt",)):
            execute(compiler, controls, flags, 42, work)
            if options.phase == "baseline":
                for source, _ in projections + [(target, 42)]:
                    fail(compiler, source, flags, BEFORE)
            else:
                for source, code in projections + [(target, 42)]:
                    execute(compiler, source, flags, code, work)
                for name, source, diagnostic in TARGET_REJECTIONS:
                    fail(compiler, write(work, name, source), flags, diagnostic)
    if options.phase == "baseline":
        print("BASELINE PASS: whole-record loans run; projected loans are currently rejected")
    else:
        print("TARGET PASS: disjoint field loans run; overlap and escape are rejected")


if __name__ == "__main__":
    main()
