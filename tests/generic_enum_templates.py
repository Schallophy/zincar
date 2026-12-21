"""Acceptance cases for checked generic functions with enum type recipes."""
from pathlib import Path
from tempfile import TemporaryDirectory
from generic_functions import CLI, ROOT, run, write

DECL = "enum Option<T> { None, Some(T) }\nenum Result<T,E> { Ok(T), Err(E) }\n"
MAIN = "fn main() i64 { return 42; }\n"

def check():
    with TemporaryDirectory(prefix="zincar-enum-template-") as d:
        w = Path(d)
        src = ROOT / "tests/fixtures/generic-enum-templates.zcr"
        for i, flags in enumerate(((), ("--safe", "--opt"), ("--safe", "--backend=llvm"),
                                   ("--safe", "--opt", "--backend=llvm"))):
            exe = w / f"run-{i}"
            run(CLI, "build", src, *flags, "-o", exe)
            run(exe, code=42)
        for target in ("macos-aarch64", "windows-x86_64"):
            run(CLI, "build", src, "--target=" + target, "--safe", "-o", w / target)
        pair = write(w, "wide", """enum Pair<T,E> { Empty, Both(T,E) }
fn pair<T>(x: T) Pair<T,i64> { return Pair<T,i64>.Both(x, 22); }
fn sum<T>(x: Pair<T,i64>) i64 {
    match (x) { case Empty() { return 0; } case Both(a,b) { return b + sizeof(Pair<T,i64>) - 4; } }
}
fn main() i64 {
    let n:i8 = 20;
    pair(n);
    return sum(pair(n));
}
""")
        for flags in ((), ("--opt", "--backend=llvm")):
            exe = w / "wide-exe"
            run(CLI, "build", pair, "--safe", *flags, "-o", exe)
            run(exe, code=42)
        for name, code, diagnostic in (
            ("missing-value", "fn f<T>(x:T) Option<T> { return; }" + MAIN, "must return a value"),
            ("return-only", "fn f<T>(x:i64) Option<T> { return Option<T>.None(); }" + MAIN, "cannot infer"),
            ("unequal-width", "fn f<T>(x:Option<T>, y:T) i64 { return 0; } fn main() i64 { let y:u8 = 4; return f(Option<i8>.None(), y); }", "conflicting T"),
            ("repeated", "fn f<T>(x:Result<T,T>) i64 { return 0; } fn main() i64 { return f(Result<i8,u8>.Ok(1)); }", "conflicting T"),
            ("fixed", "fn f<T>(x:Result<T,i32>) i64 { return 0; } fn main() i64 { return f(Result<i8,u32>.Ok(4)); }", "different fixed"),
            ("nominal", "enum Other<V> { None, Some(V) } fn f<T>(x:Option<T>) i64 { return 0; } fn main() i64 { return f(Other<i8>.Some(4)); }", "different nominal"),
            ("unchecked-unused", "fn f<T>(x:T) Option<T> { return Option<i8>.None(); }" + MAIN, "enum type mismatch"),
            ("incomplete-match", "fn f<T>(x:Option<T>) T { match (x) { case Some(v) { return v; } } }" + MAIN, "missing match arm"),
            ("pointer", "fn f<T>(x:*Option<T>) T { return 0; }" + MAIN, "enum cannot be a pointer"),
            ("nested", "fn f<T>(x:Option<Option<T>>) T { return 0; }" + MAIN, "concrete scalar"),
        ):
            assert diagnostic in run(CLI, "check", write(w, name, DECL + code), code=1).stderr, name
        lib = w / "option.zcr"
        app = write(w, "module", 'use option\nfn main() i64 { let n:i8 = 42; let x = option::some(n); return option::unwrap(x,n); }')
        for vis in ("pub ", ""):
            lib.write_text("module option;\n" + vis + DECL + """
pub fn some<T>(n:T) self::Option<T> { return self::Option<T>.Some(n); }
pub fn unwrap<T>(x:self::Option<T>, fallback:T) T {
    match (x) { case None() { return fallback; } case Some(v) { return v; } }
}
""", encoding="utf-8")
            if vis:
                exe = w / "module-exe"
                run(CLI, "build", app, "--module-source", str(lib), "--safe", "--opt", "-o", exe)
                run(exe, code=42)
            else:
                assert "private generic enum" in run(CLI, "check", app, "--module-source", str(lib), code=1).stderr


if __name__ == "__main__":
    check()
