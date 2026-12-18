"""Short declaration parser, native/IR, and legacy binding regressions."""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"
FIXTURE = ROOT / "tests/fixtures/short-binding.zcr"


def run(*args, want=0, message=None):
    p = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert p.returncode == want, (args, p.returncode, p.stdout, p.stderr)
    if message:
        assert message in p.stderr, (args, p.stderr)
    return p


def main():
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        # Build first so the native frontend used for IR is the same checkout.
        for flags in ((), ("--safe", "--opt")):
            app = work / "probe"
            run(CLI, "build", FIXTURE, *flags, "-o", app)
            run(app, want=42)
            compiler = ROOT / ".build/zincar1"
            if not compiler.exists():
                compiler = next(p for p in (ROOT / ".build").glob("zincar1.*") if p.is_file())
            ir = work / "probe.ir"
            raw = run(compiler, FIXTURE, "--emit=ir", *flags).stdout
            ir.write_text(raw, encoding="utf-8")
            run(sys.executable, "-B", "-m", "ir.interp", ir, want=42)

        for source, diagnostic in (
            ("fn main() { x : = 1; return x; }", "write := without whitespace"),
            ("fn main() { x :\n= 1; return x; }", "write := without whitespace"),
            ("fn main() { x : /* gap */ = 1; return x; }", "write := without whitespace"),
            ("fn main() { let x = 1; x = 2; return x; }", "let binding and cannot be reassigned"),
            ("fn main() { x = 1; return x; }", "undefined variable"),
            ("fn main() { x := 1; x := 2; return x; }", "duplicate definition in the same scope"),
            ("fn main() { x := 1?; return x; }", "? requires an immutable let binding"),
        ):
            path = work / "reject.zcr"
            path.write_text(source, encoding="utf-8")
            run(CLI, "check", path, want=1, message=diagnostic)

        path = work / "top-level.zcr"
        path.write_text("x := 1; fn main() { return x; }", encoding="utf-8")
        run(CLI, "check", path, want=1)

        # The current Python frontend accepts the same contiguous operator in
        # the subset it owns; frozen Python generations are untouched.
        path = work / "python.zcr"
        path.write_text("fn main() { x := 40; x = x + 2; return x; }", encoding="utf-8")
        new = run(sys.executable, "-B", "cc/front/parser.py", path).stdout
        path.write_text("fn main() { var x = 40; x = x + 2; return x; }", encoding="utf-8")
        old = run(sys.executable, "-B", "cc/front/parser.py", path).stdout
        assert new == old, (new, old)
    print("SHORT BINDING PASS: native, IR, inferred types, legacy immutability and rejections")


if __name__ == "__main__":
    main()
