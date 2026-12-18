"""Acceptance for the proposed live frontend; rejects are not yet implemented."""
from pathlib import Path
import argparse
import os
import platform
import subprocess
import sys
import tempfile


HERE = Path(__file__).resolve().parent / "fixtures"
BAD = (
    ("binder", "for var i in 0..1 {}", "range loop index"),
    ("missing-in", "for i of 0..1 {}", "expected 'in'"),
    ("spaced-dots", "for i in 0. .1 {}", "adjacent '..'"),
    ("split-dots", "for i in 0.\n.1 {}", "adjacent '..'"),
    ("inclusive", "for i in 0..=1 {}", "only half-open"),
    ("extra-end", "for i in 0..1..3 {}", "expected range loop body"),
    ("missing-start", "for i in ..2 {}", "expected lower bound"),
    ("missing-end", "for i in 0.. {}", "expected upper bound"),
    ("step-expression", "for i in 0..1 by 1 {}", "expected range loop body"),
    ("float", "for i in f64_from_i64(0)..1 {}", "range bounds must be i64"),
    ("string", 'for i in "0"..1 {}', "range bounds must be i64"),
    ("typed-bool", "let x: bool = true; for i in 0..x {}", "range bounds must be i64"),
    ("unsigned", "let x: u64 = 1; for i in x..2 {}", "range bounds must be i64"),
    ("unknown", "for i in missing..2 {}", "undefined variable"),
    ("immutable", "for i in 0..1 { i = 42; }", "cannot be reassigned"),
    ("unsafe-immutable", "for i in 0..1 { unsafe { i = 42; } }", "cannot be reassigned"),
    ("same-scope-shadow", "for i in 0..1 { let i = 4; }", "duplicate definition"),
    ("index-leak", "for i in 0..1 {} return i;", "undefined variable"),
    ("scope-in-start", "for i in i..1 {}", "undefined variable"),
    ("scope-in-end", "for i in 0..i {}", "undefined variable"),
    ("no-range-value", "let r = 0..1;", "expected"),
    ("literal-overflow", "for i in 0..9223372036854775808 {}", "out of i64 range"),
)


def run(args, root, expected=0, diagnostic=None):
    p = subprocess.run(args, cwd=root, text=True, capture_output=True, timeout=180)
    assert p.returncode == expected, (args, p.returncode, p.stdout, p.stderr)
    if diagnostic is not None:
        assert diagnostic in p.stderr.lower(), (args, diagnostic, p.stderr)
    else:
        assert not p.stderr, (args, p.stderr)
    return p.stdout


def main():
    args = argparse.ArgumentParser()
    args.add_argument("checkout", type=Path, nargs="?", default=HERE.parents[1])
    args.add_argument("--legacy-only", action="store_true")
    args.add_argument("--compiler", type=Path, help="explicit native stage-one compiler")
    opts = args.parse_args()
    root = opts.checkout.resolve(strict=True)
    cli = [str(root / "bin" / "zincar")]
    if os.name == "nt":
        cli = ["cmd", "/d", "/c", str(root / "bin" / "zincar.cmd")]
    cc_names = {"Darwin": "zincar1.aarch64" if platform.machine() == "arm64" else "zincar1.macos",
                "Windows": "zincar1.exe", "Linux": "zincar1"}
    cc = opts.compiler or root / ".build" / cc_names[platform.system()]
    with tempfile.TemporaryDirectory(prefix="zincar-for-range-acceptance-") as tmp:
        tmp = Path(tmp)
        fixtures = ("range-legacy.zcr",) if opts.legacy_only else ("range-legacy.zcr", "range-for.zcr")
        for fixture in fixtures:
            for flags in ((), ("--safe", "--opt")):
                app = tmp / ("app.exe" if os.name == "nt" else "app")
                source = (HERE / fixture).as_posix()
                run([*cli, "build", source, *flags, "-o", str(app)], root)
                run([str(app)], root, expected=42)
                ir = tmp / "fixture.ir"
                ir.write_text(run([str(cc), source, "--emit=ir", *flags], root), encoding="utf-8")
                run([sys.executable, "-B", "-m", "ir.interp", str(ir)], root, expected=42)
        if not opts.legacy_only:
            source = tmp / "reject.zcr"
            for case, body, diagnostic in BAD:
                source.write_text(f"fn main() i64 {{\n    {body}\n    return 0;\n}}\n", encoding="ascii")
                try:
                    run([*cli, "check", source.as_posix()], root, expected=1, diagnostic=diagnostic)
                except AssertionError as exc:
                    raise AssertionError(f"{case}: {exc}") from exc
    print("PASS: C-style for and while" if opts.legacy_only else
          "PASS: integer range, C-style for, while, parser/semantic rejections")


if __name__ == "__main__":
    main()
