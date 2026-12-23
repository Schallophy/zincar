"""Zero-copy, scoped access to startup argument bytes."""
from pathlib import Path
import subprocess
import sys
SOURCE = """use std.args
use std.io

fn find(needle: scoped readonly u8[]) i64 {
    let text: readonly u8[] = "A\u8bcd😀Z";
    for (var i = 0; i + len(needle) <= len(text); i = i + 1) {
        var k = 0;
        while (k < len(needle) && text[i + k] == needle[k]) { k = k + 1; }
        if (k == len(needle)) { return i; }
    }
    return -1;
}

fn echo(bytes: scoped readonly u8[]) i64 {
    return io::write_all(io::STDOUT, bytes);
}

fn main() i64 {
    if (args::count() < 2) { return 3; }
    if (echo(argv_view(1)) < 0) { return 4; }
    return find(argv_view(1)) + 43;
}
"""


def exercise(compiler, root, target, work, *, build, cli, env=None):
    def run(*args, cwd=root):
        return subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=90)

    def check(p, status, out):
        assert (p.returncode, p.stdout, p.stderr) == (status, out, b""), p

    src = work / "argv.zcr"
    source_arg = src.relative_to(root.resolve()) if sys.platform == "win32" else src
    src.write_text(SOURCE, encoding="utf-8")
    if cli is not None:
        check(run(*cli, "run", "--safe", source_arg, "--", "😀"), 47, "😀".encode())
        check(run(*cli, "run", "--safe", source_arg, "--"), 3, b"")
    for suffix, flags in (("", ()), ("-opt", ("--opt",))):
        exe = build("argv-view" + suffix, source_arg, *flags)
        for args, (status, out) in [((), (3, b"")), (("",), (43, b"")),
                                     (("😀",), (47, "😀".encode())),
                                     (("missing",), (42, b"missing"))]:
            check(run(exe, *args, cwd=work), status, out)

    def emit_ir():
        return run(compiler, source_arg, "--safe", "--emit=ir", "--target=" + target,
                   "--stdlib-root=" + (root / "lib").as_posix())

    src.write_text("fn size(b: scoped readonly u8[]) i64 { return len(b); }\n"
                   "fn main() i64 { return size(argv_view(0)); }", encoding="utf-8")
    ir = emit_ir()
    assert ir.returncode == 0 and not ir.stderr, ir
    assert b"alloca" not in ir.stdout and b"memcpy" not in ir.stdout and b"load1[" in ir.stdout, ir.stdout

    for suffix, ordinal in (("negative", "-1"), ("missing", "1")):
        src.write_text("fn size(b: scoped readonly u8[]) i64 { return len(b); }\n"
                       f"fn main() i64 {{ return size(argv_view({ordinal})); }}", encoding="utf-8")
        trap = run(build("argv-view-trap-" + suffix, source_arg), cwd=work)
        assert trap.returncode == 1 and not trap.stdout and b"index out of bounds" in trap.stderr, trap
    for text in (
        "fn main() i64 { let a = argv_view(0); return len(a); }",
        "fn f(b: readonly u8[]) i64 { return len(b); } fn main() i64 { return f(argv_view(0)); }",
        "fn f(b: scoped readonly u8[]) i64 { unsafe { return ptr(b); } } fn main() i64 { return f(argv_view(0)); }",
        "fn f(b: scoped readonly u8[]) readonly u8[] { return b; } fn main() i64 { f(argv_view(0)); return 0; }",
        "fn f(b: scoped readonly u8[]) i64 { b[0] = 1; return 0; } fn main() i64 { return f(argv_view(0)); }",
        'fn f(b: scoped readonly u8[]) i64 { return len(b); } fn main() i64 { return f(argv_view("x")); }',
    ):
        src.write_text(text, encoding="utf-8")
        result = emit_ir()
        assert result.returncode and not result.stdout and result.stderr, (text, result)
