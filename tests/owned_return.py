"""Return an owned byte buffer via executed native and IR artifacts."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path("tests/fixtures/owned-return.zcr")


def exercise(compiler, root, target, work, *, build, env=None):
    def compile_ir(src, *flags):
        extra = ["--module-source=lib/utf8.zcr"] if src == FIXTURE else []
        return subprocess.run([compiler, src.as_posix(), "--safe", "--emit=ir",
                               "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix(),
                               *extra, *flags],
                              cwd=root, env=env, capture_output=True, timeout=90)

    def verify(command):
        p = subprocess.run(command, cwd=work, env=env, capture_output=True, timeout=20)
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p

    for suffix, flags in (("", ()), ("-opt", ("--opt",))):
        verify([build("owned-return" + suffix, FIXTURE, *flags)])
        result = compile_ir(FIXTURE, *flags)
        assert result.returncode == 0 and not result.stderr, result
        path = work / ("owned-return" + suffix + ".ir")
        path.write_bytes(result.stdout)
        driver = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                  "runpy.run_module('ir.interp', run_name='__main__')")
        verify([sys.executable, "-I", "-B", "-c", driver, str(ROOT), path])

    bad = work / "owned-return-reject.zcr"
    for source, error in (
        ("fn main() owned_bytes { let v = owned_bytes(); return v; }", b"non-entry"),
        ("fn fail(b: mut owned_bytes) owned_bytes { return b; } "
         "fn main() i64 { return 0; }", b"cannot return a borrowed byte buffer"),
        ("fn fail(n: i64) owned_bytes { let b = owned_bytes(); if (n) { return b; } } "
         "fn main() i64 { return 0; }", b"may not fall through"),
        ("fn make() owned_bytes { let b = owned_bytes(); return b; } "
         "fn main() i64 { make(); return 0; }", b"bind an owned byte result"),
        ("fn make() owned_bytes { let b = owned_bytes(); return b; } "
         "fn main() i64 { var b = make(); return 0; }", b"bind an owned byte result"),
        ("fn fail() owned_bytes { let b = owned_bytes(); bytes_release(b); return b; } "
         "fn main() i64 { return 0; }", b"cannot be used after release"),
    ):
        bad.write_text(source, encoding="utf-8")
        p = compile_ir(bad)
        assert p.returncode != 0 and error in p.stderr, p
    print("OWNED RETURN PASS: native + IR default/opt and return rejection cases")
