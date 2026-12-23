"""Black-box characterization of binding, view, and aggregate semantics."""
from pathlib import Path
from tempfile import TemporaryDirectory
from generic_functions import CLI, ROOT, run, write

MAIN = "\nfn main() i64 { return 42; }\n"
FIXTURE = ROOT / "tests/fixtures/value-semantics.zcr"


def check():
    with TemporaryDirectory(prefix="zincar-value-semantics-") as directory:
        work = Path(directory)
        for tag, flags in (
            ("raw", ()),
            ("native", ("--safe",)),
            ("native-opt", ("--safe", "--opt")),
            ("llvm", ("--safe", "--backend=llvm")),
            ("llvm-opt", ("--safe", "--backend=llvm", "--opt")),
        ):
            target = work / tag
            run(CLI, "build", FIXTURE, *flags, "-o", target)
            run(target, code=42)
        for name, snippet, diag in (
            ("array-return", "fn f() [1]u8 { let a:[1]u8 = []; return a; }", "cannot return fixed array ownership"),
            ("slice-return", "fn f() readonly u8[] { let a:[2]u8 = []; return a[0..1]; }", "points into this function's own alloc"),
            ("slice-alias-return", "fn tail(a:readonly u8[]) readonly u8[] { return a[0..1]; } fn f() readonly u8[] { let a:[2]u8 = []; let alias:readonly u8[] = a; return tail(alias); }", "points into this function's own alloc"),
            ("enum-return", "enum E { Item(str) } fn f() E { var p:str = 0; unsafe { p = alloc(8); } return E.Item(p); }", "points into this function's own alloc"),
            ("array-argument", "fn f(a:[1]u8) i64 { return a[0]; }", "cannot take fixed array"),
            ("struct-argument", "struct S { x:i64 } fn f(s:*S) i64 { return 0; }", "raw pointer/array"),
            ("nested-struct", "struct S { x:i64 } struct Box { s:S, text:str }", "nested record values require pointer-free"),
            ("nested-enum", "enum A { Item(i64) } enum B { Item(A) }", "payload"),
            ("mutable-enum", "enum E { Item(i64) } fn f() i64 { var e = E.Item(0); return 0; }", "bindings require let"),
            ("distinct-slice", "fn f(s:readonly i16[]) readonly u16[] { return s; }", "cannot view i16 elements as"),
        ):
            code = write(work, name, snippet + MAIN)
            stderr = run(CLI, "check", code, "--safe", code=1).stderr
            assert diag in stderr, (name, stderr)


if __name__ == "__main__":
    check()
    print("Value semantics characterization: checks passed")
