"""Exercise byte-ownership transfer using native code and the public IR runner."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path("tests/fixtures/owned-transfer.zcr")


def exercise(compiler, root, target, work, *, build, env=None):
    def compile_ir(src, *flags):
        extra = ["--module-source=lib/utf8.zcr"] if src == FIXTURE else []
        return subprocess.run([compiler, src.as_posix(), "--safe", "--emit=ir",
                               "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix(),
                               *extra, *flags],
                              cwd=root, env=env, capture_output=True, timeout=90)

    for suffix, flags in (("", ()), ("-opt", ("--opt",))):
        exe = build("owned-transfer" + suffix, FIXTURE, *flags)
        p = subprocess.run([exe], cwd=work, env=env, capture_output=True, timeout=15)
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p
        ir = compile_ir(FIXTURE, *flags)
        assert ir.returncode == 0 and not ir.stderr, ir
        path = work / ("owned-transfer" + suffix + ".ir")
        path.write_bytes(ir.stdout)
        driver = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                  "runpy.run_module('ir.interp', run_name='__main__')")
        p = subprocess.run([sys.executable, "-I", "-B", "-c", driver, str(ROOT), path],
                           cwd=work, env=env, capture_output=True, timeout=30)
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p

    bad = work / "owned-transfer-reject.zcr"
    for source, error in (
        ("fn main() i64 { let a = owned_bytes(); return bytes_take(a, a); }", b"mutably borrowed"),
        ("fn take(src: mut owned_bytes) i64 { let dst = owned_bytes(); "
         "return bytes_take(dst, src); } fn main() i64 { return 0; }", b"not a borrowed buffer"),
        ("fn main() i64 { let dst = owned_bytes(); let src = owned_bytes(); "
         "bytes_release(src); return bytes_take(dst, src); }", b"cannot be used after release"),
    ):
        bad.write_text(source, encoding="utf-8")
        p = compile_ir(bad)
        assert p.returncode != 0 and error in p.stderr, p
    print("OWNED TRANSFER PASS: native + IR default/opt and ownership rejection cases")
