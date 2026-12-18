"""Exercise the sealed Text owner and a real no-unsafe script."""
from pathlib import Path
import random
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path("tests/fixtures/text-value.zcr")
EXAMPLE = Path("examples/text-join.zcr")


def exercise(compiler, root, target, work, *, build, env=None):
    def run(args, cwd=work):
        return subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=20)

    def compile_ir(source, *flags):
        return subprocess.run(
            [compiler, source.as_posix(), "--safe", "--emit=ir", "--target=" + target,
             "--stdlib-root=" + (root / "lib").as_posix(), *flags],
            cwd=root, env=env, capture_output=True, timeout=90)

    for suffix, flags in (("", ()), ("-opt", ("--opt",))):
        p = run([build("text-value" + suffix, FIXTURE, *flags)])
        assert (p.returncode, p.stdout, p.stderr) == (42, "A\0中😀\n\n".encode("utf-8"), b""), p
        ir = compile_ir(FIXTURE, *flags)
        assert ir.returncode == 0 and not ir.stderr, ir
        path = work / ("text-value" + suffix + ".ir")
        path.write_bytes(ir.stdout)
        driver = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                  "runpy.run_module('ir.interp', run_name='__main__')")
        p = run([sys.executable, "-I", "-B", "-c", driver, str(ROOT), path])
        assert (p.returncode, p.stdout, p.stderr) == (42, "A\0中😀\n\n".encode("utf-8"), b""), p

    literal = work / "text-ascii-literal.zcr"
    literal.write_text('fn main() i64 { let t = text(); return text_append(t, "ASCII\\0"); }',
                       encoding="utf-8")
    literal_ir = compile_ir(literal)
    assert literal_ir.returncode == 0 and not literal_ir.stderr, literal_ir
    assert b"-84" not in literal_ir.stdout, literal_ir.stdout

    bad = work / "text-owner-reject.zcr"
    for source, diagnostic in (
        ("fn main() i64 { let t = text(); return bytes_write(t, 0, 255); }",
         b"expected a named local owned byte buffer"),
        ("fn main() i64 { let b = owned_bytes(); return text_append(b, \"a\"); }",
         b"expected a named Text owner"),
        ("fn main() i64 { let t = text(); return text_append(t, text_view(t)); }",
         b"mutably borrowed"),
        ("fn make() Text { let b = owned_bytes(); return b; } fn main() i64 { return 0; }",
         b"expected a named Text owner"),
        ("fn make() owned_bytes { let b = text(); return b; } fn main() i64 { return 0; }",
         b"expected a named local owned byte buffer"),
        ("fn main() i64 { let t = text(); let leaked: []u8 = text_view(t); return len(leaked); }",
         b"must not escape"),
    ):
        bad.write_text(source, encoding="utf-8")
        p = compile_ir(bad)
        assert p.returncode != 0 and diagnostic in p.stderr, p

    join = build("text-join", EXAMPLE, "--opt")
    for args in ((), ("", "猫", "😀"), ("e\u0301", "Hello"), ("界" * 256, "fin")):
        p = run([join, *args])
        assert (p.returncode, p.stdout, p.stderr) == (0, " ".join(args).encode() + b"\n", b""), p
    if sys.platform != "win32":
        # Args cannot contain NUL, which the fixture covers with a byte view.
        rng = random.Random(0x7E57)
        data = [bytes([i]) for i in range(1, 256)]
        data += [bytes(rng.randrange(1, 256) for _ in range(rng.randrange(2, 10))) for _ in range(64)]
        data += [b"\xe0\xa0\x80", b"\xf4\x8f\xbf\xbf", b"\xf4\x90\x80\x80",
                 b"\xf0\x8f\xbf\xbf", b"\xed\xa0\x80", b"\xdf\xbf"]
        for sample in data:
            p = run([join, b"prefix", sample])
            try:
                sample.decode("utf-8", "strict")
            except UnicodeDecodeError:
                assert (p.returncode, p.stdout, p.stderr) == (
                    2, b"", b"text-join: invalid UTF-8 argument\n"), (sample, p)
            else:
                assert (p.returncode, p.stdout, p.stderr) == (
                    0, b"prefix " + sample + b"\n", b""), (sample, p)
    print("TEXT VALUE PASS: native/IR, no raw mutation, byte-exact join and strict UTF-8 oracle")
