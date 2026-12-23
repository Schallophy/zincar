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
        extra = ["--module-source=lib/utf8.zcr"] if source == FIXTURE else []
        return subprocess.run(
            [compiler, source.as_posix(), "--safe", "--emit=ir", "--target=" + target,
             "--stdlib-root=" + (root / "lib").as_posix(), *extra, *flags],
            cwd=root, env=env, capture_output=True, timeout=90)

    for suffix, flags in (("", ()), ("-opt", ("--opt",))):
        p = run([build("text-value" + suffix, FIXTURE, *flags)])
        assert (p.returncode, p.stdout, p.stderr) == (42, "A\0\u4e2d😀\n\n".encode("utf-8"), b""), p
        ir = compile_ir(FIXTURE, *flags)
        assert ir.returncode == 0 and not ir.stderr, ir
        read = ir.stdout.split(b"fn measure_text(", 1)[1].split(b"\nfn ", 1)[0]
        target_read = ir.stdout.split(b"fn measure_alias(", 1)[1].split(b"\nfn ", 1)[0]
        for body in (read, target_read):
            assert all(op not in body for op in (b"mem_alloc", b"mem_free", b"alloca", b"store[")), body
        path = work / ("text-value" + suffix + ".ir")
        path.write_bytes(ir.stdout)
        driver = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
                  "runpy.run_module('ir.interp', run_name='__main__')")
        p = run([sys.executable, "-I", "-B", "-c", driver, str(ROOT), path])
        assert (p.returncode, p.stdout, p.stderr) == (42, "A\0\u4e2d😀\n\n".encode("utf-8"), b""), p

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
        ("fn main() i64 { let t = text(); let leaked: readonly u8[] = text_view(t); return len(leaked); }",
         b"must not escape"),
        ('fn f(t: Text) i64 { return text_append(t, "x"); } fn main() i64 { return 0; }',
         b"cannot modify a read-only Text parameter"),
        ("fn f(t: Text) i64 { let b = owned_bytes(); return text_swap_bytes(t, b); }"
         " fn main() i64 { return 0; }", b"cannot modify a read-only Text parameter"),
        ("fn f(t: Text) Text { return t; } fn main() i64 { return 0; }",
         b"cannot return a read-only Text parameter"),
        ('use std.result\nfn f(t: Text) result::Result<Text,i64> {'
         " return result::Result<Text,i64>.Ok(t); } fn main() i64 { return 0; }",
         b"cannot return a read-only Text parameter"),
        ("fn f(t: Text) readonly u8[] { return text_view(t); } fn main() i64 { return 0; }",
         b"cannot prove the returned view"),
        ("fn f(t: Text) i64 { let copy = t; return 0; } fn main() i64 { return 0; }",
         b"Text may only be named directly"),
        ("fn f(t: Text) i64 { return text_len(t); } fn main() i64 { return f(1); }",
         b"expected a named Text owner"),
        ('fn f(t: Text, k:i64) i64 { return k; }'
         ' fn main() i64 { let x = text(); return f(x, text_append(x, "q")); }',
         b"in use by a scoped byte view"),
        ('fn f(t: Text) i64 { return text_len(t); }'
         ' fn main() i64 { let x = text(); defer f(x); return 0; }',
         b"defer cannot capture a Text parameter"),
        ('fn f(t: Text) i64 { return text_len(t); }'
         ' fn main() i64 { defer f(0); return 0; }',
         b"defer cannot capture a Text parameter"),
        ("fn f<T>(t: Text, other: T) i64 { return 0; } fn main() i64 { return 0; }",
         b"Text parameters require an ordinary safe non-entry function"),
        ("unsafe fn f(t: Text) i64 { return 0; } fn main() i64 { return 0; }",
         b"Text parameters require an ordinary safe non-entry function"),
        ("fn zcr_f(t: Text) i64 { return 0; } fn main() i64 { return 0; }",
         b"Text parameters require an ordinary safe non-entry function"),
        ("fn f(t: mut Text) i64 { return 0; } fn main() i64 { return 0; }",
         b"Text parameters require an ordinary safe non-entry function"),
        ("fn main(t: Text) i64 { return 0; }",
         b"Text parameters require an ordinary safe non-entry function"),
    ):
        bad.write_text(source, encoding="utf-8")
        p = compile_ir(bad)
        assert p.returncode != 0 and diagnostic in p.stderr, p

    for source in ('extern "C" fn f(t: Text) i64;', 'export "C" fn f(t: Text) i64 { return 0; }'):
        bad.write_text(source, encoding="utf-8")
        p = subprocess.run([compiler, bad.as_posix(), "--safe", "--c-abi",
                            "--emit=elf-asm", "--target=linux-x86_64"],
                           cwd=root, env=env, capture_output=True, timeout=90)
        assert p.returncode != 0 and b"Text parameters require an ordinary safe non-entry function" in p.stderr, p

    join = build("text-join", EXAMPLE, "--opt")
    for args in ((), ("", "\u732b", "😀"), ("e\u0301", "Hello"), ("\u754c" * 256, "fin")):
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
    print("TEXT VALUE PASS: native/IR, read-only Text calls, sealed Text, strict UTF-8 oracle")
