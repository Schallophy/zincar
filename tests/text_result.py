"""Execute fallible Text ownership on native code and the IR runner."""
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path("tests/fixtures/text-result.zcr")
EXAMPLE = Path("examples/text-prefix-result.zcr")


def exercise(compiler, root, target, work, *, build, env=None):
    def run(args, cwd=work):
        return subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=30)

    def compile_ir(src, *flags):
        return subprocess.run([compiler, src.as_posix(), "--safe", "--emit=ir",
                               "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix(), *flags],
                              cwd=root, env=env, capture_output=True, timeout=90)

    for suffix, flags in (("", ("--no-opt",)), ("-opt", ("--opt",))):
        p = run([build("text-result" + suffix, FIXTURE, *flags)])
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p
        ir = compile_ir(FIXTURE, *flags)
        assert ir.returncode == 0 and not ir.stderr, ir
        if "--no-opt" in flags:
            wrapper = re.search(rb"^fn forward\(.*?(?=^fn |\Z)", ir.stdout, re.MULTILINE | re.DOTALL)
            assert wrapper and b"alloca" not in wrapper.group(), wrapper
            assert b"call relay(" in wrapper.group() and b"call note(" in wrapper.group(), wrapper.group()
        path = work / ("text-result" + suffix + ".ir")
        path.write_bytes(ir.stdout)
        driver = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                  "runpy.run_module('ir.interp', run_name='__main__')")
        p = run([sys.executable, "-I", "-B", "-c", driver, str(ROOT), path])
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p

    imported = 'use std.result\n'
    maker = ("fn make() result::Result<Text,i64> { let t = text(); "
             "return result::Result<Text,i64>.Ok(t); } ")
    bad = work / "text-result-reject.zcr"
    for source, diagnostic in (
        ('enum Fake<T,E> { Ok(T), Err(E) } fn bad() Fake<Text,i64> {} fn main() i64 { return 0; }',
         b"only supported in the standard Result"),
        (imported + "fn bad(t: result::Result<Text,i64>) i64 { return 0; } fn main() i64 { return 0; }",
         b"not a by-value parameter"),
        (imported + maker + "fn main() i64 { make(); return 0; }", b"consume Result<Text,E>"),
        (imported + "fn main() i64 { return sizeof(result::Result<Text,i64>); }", b"no public value layout"),
        (imported + maker + "fn main() i64 { let result = make(); return 0; }", b"consume Result<Text,E>"),
        (imported + maker + "fn wrong() result::Result<i64,i32> { let v = make()?; "
         "return result::Result<i64,i32>.Ok(0); } fn main() i64 { return 0; }", b"error type must match exactly"),
        (imported + "fn wrong() result::Result<Text,i64> { let b = owned_bytes(); "
         "return result::Result<Text,i64>.Ok(b); } fn main() i64 { return 0; }", b"expected a named Text owner"),
        (imported + "fn broken(n: i64) result::Result<Text,i64> { if (n == 0) { "
         "return result::Result<Text,i64>.Err(-1); } } fn main() i64 { return 0; }", b"may not fall through"),
    ):
        bad.write_text(source, encoding="utf-8")
        p = compile_ir(bad)
        assert p.returncode != 0 and diagnostic in p.stderr, p

    exe = build("text-prefix-result", EXAMPLE, "--opt")
    p = run([exe, "\u524d:", "\u732b😀"])
    assert (p.returncode, p.stdout, p.stderr) == (0, "\u524d:\u732b😀".encode(), b""), p
    if sys.platform != "win32":
        p = run([exe, b"safe-prefix", b"\xff"])
        assert (p.returncode, p.stdout, p.stderr) == (1, b"", b"text-prefix-result: invalid UTF-8\n"), p
    print("OWNED TEXT RESULT PASS: native/IR, chained ?, defers, and no output on invalid input")
