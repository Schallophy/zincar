"""Native/IR checks for consuming match on the standard owning Text result."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path("tests/fixtures/text-match.zcr")


def exercise(compiler, root, target, work, *, build, env=None):
    def run(args, cwd=work):
        return subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=30)

    def compile_ir(src, *flags):
        return subprocess.run([compiler, src.as_posix(), "--safe", "--emit=ir",
                               "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix(), *flags],
                              cwd=root, env=env, capture_output=True, timeout=90)

    for suffix, flags in (("", ()), ("-opt", ("--opt",))):
        p = run([build("text-match" + suffix, FIXTURE, *flags)])
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p
        ir = compile_ir(FIXTURE, *flags)
        assert ir.returncode == 0 and not ir.stderr, ir
        path = work / ("text-match" + suffix + ".ir")
        path.write_bytes(ir.stdout)
        driver = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                  "runpy.run_module('ir.interp', run_name='__main__')")
        p = run([sys.executable, "-I", "-B", "-c", driver, str(ROOT), path])
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p

    header = ('import "std:result";\nfn make() result::Result<Text,i64> { '
              'let t = text(); return result::Result<Text,i64>.Ok(t); } ')
    bad = work / "text-match-reject.zcr"
    for source, diagnostic in (
        ("fn main() i64 { match (make()) { case Ok(t) {} } return 0; }",
         b"requires both Ok and Err arms"),
        ("fn main() i64 { match (make()) { case Ok(t) {} case Err(_) {} } return text_len(t); }",
         b"expected a named Text owner"),
        ("fn main() i64 { match (make()) { case Ok(t) { let rest = t; } case Err(_) {} } return 0; }",
         b"Text may only be named directly by text operations"),
        ("fn f() f64 { match (make()) { case Ok(t) {} case Err(_) {} } return f64_from_i64(0); } "
         "fn main() i64 { return 0; }", (b"ordinary f64 requires standalone Linux" if target == "macos-x86_64"
          else b"without an f64 result")),
    ):
        bad.write_text(header + source, encoding="utf-8")
        p = compile_ir(bad)
        assert p.returncode != 0 and diagnostic in p.stderr, p
    print("OWNED TEXT MATCH PASS: normal exit, nested jumps, return, ?, transfer and rejection cases")
