"""Retired short declaration diagnostics and let/var binding regressions."""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"
PROGRAM = """struct Counter {
    value: i64,
}

fn increment(c: mut Counter) i64 {
    c.value = c.value + 1;
    return c.value;
}

fn main() i64 {
    var x = 39;
    var y = Counter { value: x };
    let rounds: i64 = 2;
    var old: i64 = 1;
    for (var i = 0; i < rounds; i = i + 1) {
        old = old + increment(mut y) - x;
    }
    {
        let x = 99;
        if (x != 99) { return 2; }
    }
    x = x + old;
    if (x != 43 || y.value != 41) { return 1; }
    return 42;
}
"""


def run(*args, want=0, message=None):
    p = subprocess.run(args, cwd=ROOT, capture_output=True, text=True, timeout=120)
    assert p.returncode == want, (args, p.returncode, p.stdout, p.stderr)
    if message:
        assert message in p.stderr, (args, p.stderr)
    return p


def main():
    with tempfile.TemporaryDirectory() as work:
        work = Path(work)
        source = work / "probe.zcr"
        source.write_text(PROGRAM, encoding="utf-8")
        # Build first so the native frontend used for IR is the same checkout.
        for flags in ((), ("--safe", "--opt")):
            app = work / "probe"
            run(CLI, "build", source, *flags, "-o", app)
            run(app, want=42)
            compiler = ROOT / ".build/zincar1"
            if not compiler.exists():
                compiler = next(p for p in (ROOT / ".build").glob("zincar1.*") if p.is_file())
            ir = work / "probe.ir"
            raw = run(compiler, source, "--emit=ir", *flags).stdout
            ir.write_text(raw, encoding="utf-8")
            run(sys.executable, "-B", "-m", "ir.interp", ir, want=42)

        retired = "short ':=' declaration is no longer supported"
        for source_text in (
            "fn main() { x := 1; return x; }",
            "fn main() { x : = 1; return x; }",
            "fn main() { x :\n= 1; return x; }",
            "fn main() { x : /* gap */ = 1; return x; }",
            "fn main() { x := 1?; return x; }",
        ):
            path = work / "reject.zcr"
            path.write_text(source_text, encoding="utf-8")
            p = run(CLI, "check", path, want=1, message=retired)
            assert "reject.zcr:1:15:" in p.stderr, (source_text, p.stderr)
            assert "use 'let x = ...;' for an immutable binding" in p.stderr, p.stderr
            assert "or 'var x = ...;' for a mutable local" in p.stderr, p.stderr

        path = work / "for.zcr"
        path.write_text("fn main() { for (i := 0; i < 2; i = i + 1) {} return 0; }", encoding="utf-8")
        p = run(CLI, "check", path, want=1, message=retired)
        assert "use 'let i = ...;' for an immutable binding" in p.stderr, p.stderr
        assert "or 'var i = ...;' for a mutable local" in p.stderr, p.stderr

        for source_text, diagnostic in (
            ("fn main() { let x = 1; x = 2; return x; }", "let binding and cannot be reassigned"),
            ("fn main() { x = 1; return x; }", "undefined variable"),
            ("fn main() { var x = 1; var x = 2; return x; }", "duplicate definition in the same scope"),
            ("fn main() { var x = 1?; return x; }", "immutable let"),
        ):
            path = work / "reject.zcr"
            path.write_text(source_text, encoding="utf-8")
            run(CLI, "check", path, want=1, message=diagnostic)

        path = work / "top-level.zcr"
        path.write_text("x := 1; fn main() { return x; }", encoding="utf-8")
        run(CLI, "check", path, want=1)
    print("SHORT BINDING PASS: let/var semantics and retired := diagnostics")


if __name__ == "__main__":
    main()
