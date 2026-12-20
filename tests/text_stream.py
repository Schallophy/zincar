"""Check zero-copy Text exchange and streaming line behavior."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]


def exercise(compiler, root, target, work, *, build, env=None):
    def run(args, data=None, cwd=work):
        p = subprocess.run(args, cwd=cwd, env=env, input=data, capture_output=True, timeout=45)
        return p.returncode, p.stdout, p.stderr

    fixture = Path("tests/fixtures/text-swap.zcr")
    for suffix, flags in (("", ()), ("-opt", ("--opt",))):
        assert run([build("text-swap" + suffix, fixture, *flags)]) == (42, b"", b"")
        status, ir, err = run([compiler, fixture.as_posix(), "--safe", "--emit=ir",
                               "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix(), *flags],
                              cwd=root)
        assert status == 0 and not err, (status, err)
        path = work / ("text-swap" + suffix + ".ir")
        path.write_bytes(ir)
        driver = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                  "runpy.run_module('ir.interp', run_name='__main__')")
        assert run([sys.executable, "-I", "-B", "-c", driver, str(ROOT), path]) == (42, b"", b"")

    exe = build("text-lines", Path("examples/text-lines.zcr"), "--opt")
    for data in (b"", b"a\0\r\n\nB\r", "\u732b\r\n😀\n".encode() * 40,
                 ("\u4e2d" * 32768 + "\r\nend").encode()):
        assert run([exe], data) == (0, data, b"")
    assert run([exe], b"good\r\n\xff\nend") == (1, b"good\r\n", b"text-lines: line 2: invalid UTF-8\n")
    print("OWNED TEXT STREAM PASS: exchange rollback, binary endings, long lines and diagnostics")
