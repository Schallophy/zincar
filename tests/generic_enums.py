"""Black-box tests for closed generic enum instances."""
from pathlib import Path
from tempfile import TemporaryDirectory
from generic_functions import CLI, ROOT, run, write


def check():
    fixture = ROOT / "tests/fixtures/generic-enums.zcr"
    decl = "enum Option<T> { None, Some(T) }\n"
    with TemporaryDirectory(prefix="zincar-enums-") as directory:
        work = Path(directory)
        for tag, flags in (
            ("native", ()), ("safe", ("--safe",)), ("opt", ("--safe", "--opt")),
            ("llvm", ("--safe", "--backend=llvm")),
        ):
            exe = work / tag
            run(CLI, "build", fixture, *flags, "-o", exe)
            run(exe, code=42)
        for target in ("macos-aarch64", "windows-x86_64"):
            run(CLI, "build", fixture, "--target=" + target, "--safe", "-o", work / target)

        for name, tail, msg in (
            ("missing", "fn main() i64 { let x = Option.Some(42); return 0; }", "requires type arguments"),
            ("unbound-open", "fn f(x: Option<T>) i64 { return 0; }", "concrete scalar"),
            ("open-return-mismatch", "fn f<T>(x:T) Option<T> { return Option<i32>.None(); }", "enum type mismatch"),
            ("arity", "fn main() i64 { let x = Option<i32,u32>.None(); return 0; }", "type arguments"),
            ("unused", "enum Bad<T,E> { One(T) } fn main() i64 { return 0; }", "unused enum type parameter"),
            ("mismatch", "fn f(x: Option<u32>) i64 { return 0; } fn main() i64 { return f(Option<i32>.None()); }", "mismatch"),
            ("nested", "fn f(x: Option<Option<i32>>) i64 { return 0; } fn main() i64 { return 0; }", "concrete scalar"),
        ):
            assert msg in run(CLI, "check", write(work, name, decl + tail), code=1).stderr, name
        for name, tail in (
            ("comparison", "fn main() i64 { let Option = 1; if (Option < 2) { return 42; } return 0; }"),
            ("sizeof", "fn main() i64 { return 26 + sizeof(Option<i16>); }"),
            ("field", """
struct Holder { value:i64 }
fn main() i64 {
    unsafe {
        let Option:*Holder = alloc(sizeof(Holder));
        Option.value = 42;
        return Option.value;
    }
}
"""),
        ):
            exe = work / name
            run(CLI, "build", write(work, name, decl + tail), "--safe", "-o", exe)
            run(exe, code=42)

        scalar = ("i8", "i16", "i32", "i64", "u8", "u16", "u32", "u64", "bool", "str")
        templates = "enum Duo<T,E> { Empty, Left(T), Right(E) }\n"
        templates += "".join(f"enum Padding{i} {{ Only }}\n" for i in range(127))
        uses = "".join(f"fn make_{a}_{b}() Duo<{a},{b}> {{ return Duo<{a},{b}>.Empty(); }}\n"
                       for a in scalar for b in scalar)
        run(CLI, "check", write(work, "ceiling", templates + uses + "fn main() i64 { return 42; }"), "--safe")

        lib = work / "option.zcr"
        app = write(work, "app", '''use option
fn main() i64 {
    match (option::value()) {
        case Some(x) { return x; }
        case None() { return 0; }
    }
}
''')
        for vis in ("pub ", ""):
            lib.write_text("module option;\n" + vis + decl +
                "pub fn value() self::Option<i32> { return self::Option<i32>.Some(42); }\n",
                encoding="utf-8")
            if not vis:
                assert "public signature cannot expose a private generic enum" in run(CLI, "check", app, "--module-source", str(lib), code=1).stderr
            else:
                exe = work / "modular"
                run(CLI, "build", app, "--module-source", str(lib), "--safe", "-o", exe)
                run(exe, code=42)


if __name__ == "__main__":
    check()
