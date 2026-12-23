"""Typed let propagation over trusted carriers; runtime cleanup and checks."""
from pathlib import Path
from tempfile import TemporaryDirectory
from generic_functions import CLI, ROOT, run, write

IMPORTS = 'use std.option\nuse std.result\n'
MAIN = "fn main() i64 { return 42; }\n"


def check():
    with TemporaryDirectory(prefix="zincar-propagation-") as d:
        w = Path(d)
        src = ROOT / "tests/fixtures/propagation-first.zcr"
        run(CLI, "check", src)
        assert "checked ordinary" in run(CLI, "check", src, "--raw", code=1).stderr
        data = w / "file"
        data.write_bytes(b"x")
        empty = w / "empty"
        empty.write_bytes(b"")
        for i, opts in enumerate(((), ("--opt",), ("--backend=llvm",), ("--opt", "--backend=llvm"))):
            exe = w / str(i)
            run(CLI, "build", src, "--safe", *opts, "-o", exe)
            run(exe, data, empty, w / "missing", code=42)
        for target in ("macos-aarch64", "windows-x86_64"):
            run(CLI, "build", src, "--safe", "--target=" + target, "-o", w / target)
        # A None taken by ? (not an explicit return) uses the same cleanup.
        none = write(w, "none", IMPORTS + """
var closed:i64 = 0;
fn clean() i64 { closed = closed + 1; return 0; }
fn empty() option::Option<i64> {
    defer clean();
    let missing = option::Option<i8>.None()?;
    return option::Option<i64>.Some(0);
}
fn main() i64 {
    match (empty()) {
        case Some(_) { return 1; }
        case None() { return 41 + closed; }
    }
}
""")
        exe = w / "none-exe"
        run(CLI, "build", none, "--safe", "--opt", "--backend=llvm", "-o", exe)
        run(exe, code=42)
        for name, code, diagnostic in (
            ("numeric", "fn f() option::Option<i64> { let x = 1?; return option::Option<i64>.Some(4); }", "use match for other types"),
            ("cross-family", "fn f() option::Option<i64> { let x = result::Result<i64,i64>.Ok(1)?; return option::Option<i64>.Some(x); }", "same standard carrier"),
            ("fixed", "fn f() result::Result<i64,u8> { let x = result::Result<i64,i8>.Ok(1)?; return result::Result<i64,u8>.Ok(x); }", "match exactly"),
            ("address", 'fn f() result::Result<i64,str> { let x = result::Result<i64,str>.Err("bad")?; return result::Result<i64,str>.Ok(x); }', "integer or bool"),
            ("annotation", "fn f() option::Option<i64> { let x:u8 = option::Option<i8>.Some(1)?; return option::Option<i64>.Some(x); }", "annotation must match"),
            ("generic", "fn f<T>(a:T) option::Option<T> { let x = option::Option<T>.Some(a)?; return option::Option<T>.Some(x); }", "checked ordinary"),
            ("unsafe", "fn f() option::Option<i64> { unsafe { let v = option::Option<i64>.None()?; return option::Option<i64>.Some(v); } }", "outside unsafe"),
            ("var", "fn f() option::Option<i64> { var x = option::Option<i64>.None()?; return option::Option<i64>.Some(x); }", "immutable let"),
            ("retired-short-for-init", "fn f() option::Option<i64> { for (x := option::Option<i64>.None()?; false; ) {} return option::Option<i64>.Some(4); }", "short ':=' declaration is no longer supported"),
            ("retired-short-numeric", "fn f() option::Option<i64> { x := 1?; return option::Option<i64>.Some(4); }", "short ':=' declaration is no longer supported"),
            ("for-init", "fn f() option::Option<i64> { for (let x = option::Option<i64>.None()?; false; ) {} return option::Option<i64>.Some(4); }", "? is not allowed in a for initializer"),
            ("non-tail", "fn f() option::Option<i64> { let x = option::Option<i64>.None()? + 1; return option::Option<i64>.Some(x); }", "end of bind"),
            ("own-lookalike", "enum Option<T> { None, Some(T) } fn f() Option<i64> { let x = Option<i64>.None()?; return Option<i64>.Some(x); }", "use match for other types"),
            ("borrow", """
fn f() option::Option<str> {
    var raw:str = 0;
    unsafe { raw = alloc(8); }
    let x = option::Option<str>.Some(raw)?;
    return option::Option<str>.Some(x);
}
""", "points into this function's own alloc"),
        ):
            path = write(w, name, IMPORTS + code + MAIN)
            assert diagnostic in run(CLI, "check", path, "--safe", code=1).stderr, name
        direct = write(w, "main", IMPORTS + "fn main() i64 { let x = option::Option<i64>.None()?; return x; }")
        assert "non-main" in run(CLI, "check", direct, "--safe", code=1).stderr


if __name__ == "__main__":
    check()
