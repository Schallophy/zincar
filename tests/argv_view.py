"""Zero-copy, scoped access to startup argument bytes."""
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"
SOURCE = """import "std:args";
import "std:io";

fn find(needle: scoped []u8) i64 {
    let text: []u8 = "A词😀Z";
    for (var i = 0; i + len(needle) <= len(text); i = i + 1) {
        var k = 0;
        while (k < len(needle) && text[i + k] == needle[k]) { k = k + 1; }
        if (k == len(needle)) { return i; }
    }
    return -1;
}

fn echo(bytes: scoped []u8) i64 {
    return io::write_all(io::STDOUT, bytes);
}

fn main() i64 {
    if (args::count() < 2) { return 3; }
    if (echo(argv_view(1)) < 0) { return 4; }
    return find(argv_view(1)) + 43;
}
"""


def run(*args):
    return subprocess.run(args, cwd=ROOT, capture_output=True, timeout=60)


def check(p, status, out):
    assert (p.returncode, p.stdout, p.stderr) == (status, out, b""), p


with tempfile.TemporaryDirectory(prefix="zincar-argv-view-") as directory:
    work = Path(directory)
    src = work / "argv.zcr"
    exe = work / "argv"
    src.write_text(SOURCE, encoding="utf-8")
    if "--installed" in sys.argv[1:]:
        check(run(CLI, "run", src, "--safe", "--", "😀"), 47, "😀".encode())
        check(run(CLI, "run", src, "--safe", "--", ""), 43, b"")
        check(run(CLI, "run", src, "--safe", "--"), 3, b"")
    for flags in ([], ["--opt"]):
        check(run(CLI, "build", src, "--safe", *flags, "-o", exe), 0, b"")
        for args, (status, out) in [((), (3, b"")), (("",), (43, b"")),
                                     (("😀",), (47, "😀".encode())),
                                     (("missing",), (42, b"missing"))]:
            check(run(exe, *args), status, out)
    src.write_text("fn size(b: scoped []u8) i64 { return len(b); }\n"
                   "fn main() i64 { return size(argv_view(0)); }")
    compiler = ROOT / ".build/zincar1"
    if compiler.exists():
        ir = run(compiler, src, "--safe", "--emit=ir")
        assert ir.returncode == 0 and b"__zincar_args" not in ir.stderr, ir
        assert b"alloca" not in ir.stdout and b"memcpy" not in ir.stdout and b"load1[" in ir.stdout, ir.stdout
    src.write_text("fn size(b: scoped []u8) i64 { return len(b); }\n"
                   "fn main() i64 { return size(argv_view(-1)); }")
    check(run(CLI, "build", src, "--safe", "-o", exe), 0, b"")
    trap = run(exe)
    assert trap.returncode != 0 and not trap.stdout and b"index out of bounds" in trap.stderr, trap
    for text in (
        "fn main() i64 { let a = argv_view(0); return len(a); }",
        "fn f(b: []u8) i64 { return len(b); } fn main() i64 { return f(argv_view(0)); }",
        "fn f(b: scoped []u8) i64 { unsafe { return ptr(b); } } fn main() i64 { return f(argv_view(0)); }",
        "fn f(b: scoped []u8) []u8 { return b; } fn main() i64 { f(argv_view(0)); return 0; }",
        "fn f(b: scoped []u8) i64 { b[0] = 1; return 0; } fn main() i64 { return f(argv_view(0)); }",
        "fn f(b: scoped []u8) i64 { return len(b); } fn main() i64 { return f(argv_view(\"x\")); }",
    ):
        src.write_text(text)
        r = run(CLI, "check", src, "--safe")
        assert r.returncode and not r.stdout and r.stderr, (text, r)
print("scoped argv bytes: UTF-8 byte offsets, no copy, checked absence, and no escape PASS")
