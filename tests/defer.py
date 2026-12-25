"""Function-scope defer parity, ordinary file cleanup and rejections."""
from pathlib import Path
from tempfile import TemporaryDirectory
from generic_functions import CLI, COMPILER, ROOT, run, write

MAIN = "fn main() i64 { return 42; }\n"
BASE = "fn clean(x:i64) i64 { return x; }\n"


def check():
    with TemporaryDirectory(prefix="zincar-defer-") as d:
        p = Path(d)
        hit = p / "file"
        hit.write_bytes(b")")
        empty = p / "empty"
        empty.write_bytes(b"")
        src = ROOT / "tests/fixtures/defer-first.zcr"
        for i, opts in enumerate((("--no-opt",), ("--opt",), ("--backend=llvm", "--no-opt"), ("--backend=llvm", "--opt"))):
            exe = p / f"run-{i}"
            run(CLI, "build", src, "--safe", *opts, "-o", exe)
            run(exe, hit, empty, p / "missing", code=42)
        ir = run(COMPILER, src, "--safe", "--emit=ir", "--no-opt").stdout
        seq = ir.split("fn sequence(", 1)[1].split("\n}", 1)[0]
        assert seq.count("call mark(") == 4, seq
        for target in ("macos-aarch64", "windows-x86_64"):
            run(CLI, "build", src, "--target=" + target, "--safe", "-o", p / target)
        for name, text, diag in (
            ("nested", "fn f() i64 { if (1) { defer clean(1); } return 0; }", "direct statement"),
            ("loop", "fn f() i64 { while (1) { defer clean(1); break; } return 0; }", "direct statement"),
            ("unsafe", "fn f() i64 { unsafe { defer clean(1); } return 0; }", "direct statement"),
            ("unsafe-fn", "unsafe fn f() i64 { defer clean(1); return 0; }", "direct statement"),
            ("generic", "fn f<T>(x:T) T { defer clean(1); return x; }", "direct statement"),
            ("bad-target", "fn f() i64 { defer len(\"hi\"); return 0; }", "concrete ordinary safe"),
            ("bad-argc", "fn f() i64 { defer clean(1,2); return 0; }", "argument count"),
            ("bad-arg", "fn f() i64 { defer clean(\"x\"); return 0; }", "integer or bool captures"),
            ("borrow", "fn f(x:str) str { defer clean(1); return x; }", "borrowed or address-bearing"),
            ("enum-borrow", "enum R { A, B(str) } fn f() R { defer clean(1); return R.A(); }", "borrowed or address-bearing"),
            ("direct", "fn f() i64 { defer clean(1)+2; return 0; }", "direct static call"),
        ):
            path = write(p, name, BASE + text + MAIN)
            assert diag in run(CLI, "check", path, "--safe", code=1).stderr, name
        other = write(p, "other", """
enum R { Ok(i64), Err(i64) }
var trace:i64 = 0;
fn defer(x:i64) i64 { return x; }
fn add(x:i64) i64 { trace = trace * 10 + x; return 0; }
fn nested() i64 { defer add(3); }
fn pair(x:i64,y:i64) i64 { trace = trace * 100 + x * 10 + y; return 0; }
fn record(x:i64) i64 { trace = trace * 10 + x; return trace % 10; }
fn arguments() i64 { defer pair(record(5), record(6)); return trace; }
fn answer() R { defer add(4); nested(); return R.Ok(42); }
fn main() i64 {
    if (arguments() != 56 || trace != 5656) { return 3; }
    trace = 0;
    let old = defer(42);
    if (old != 42) { return 1; }
    match (answer()) {
        case Ok(v) { if (trace == 34) { return v; } return 2; }
        case Err(e) { return e; }
    }
}
""")
        exe = p / "other.exe"
        for opts in (("--no-opt",), ("--backend=llvm", "--opt")):
            run(CLI, "build", other, "--safe", *opts, "-o", exe)
            run(exe, code=42)


if __name__ == "__main__":
    check()
