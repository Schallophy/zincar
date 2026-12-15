"""Black-box tests of local record values and their closed ABI boundary."""
from pathlib import Path
from tempfile import TemporaryDirectory
from generic_functions import CLI, ROOT, run, write

MAIN = "\nfn main() i64 { return 42; }\n"
ROW = "struct Row { tag:u8, count:i16 }\n"


def check():
    with TemporaryDirectory(prefix="zincar-records-") as directory:
        work = Path(directory)
        fixture = ROOT / "tests/fixtures/record-local.zcr"
        for n, flags in enumerate(((), ("--safe",), ("--safe", "--opt"),
                                   ("--safe", "--backend=llvm"),
                                   ("--safe", "--backend=llvm", "--opt"))):
            exe = work / str(n)
            run(CLI, "build", fixture, *flags, "-o", exe)
            run(exe, code=42)
        for target in ("macos-aarch64", "windows-x86_64"):
            run(CLI, "build", fixture, "--target=" + target, "--safe", "-o", work / target)
        for name, body, diagnostic in (
            ("missing", "fn f() i64 { let r = Row { tag:1 }; return 0; }", "every record field exactly once"),
            ("duplicate", "fn f() i64 { let r = Row { tag:1, tag:2 }; return 0; }", "expected record field count"),
            ("order", "fn f() i64 { let r = Row { count:1, tag:2 }; return 0; }", "expected record field tag"),
            ("immutable", "fn f() i64 { let r = Row { tag:1, count:1 }; r.tag = 2; return 0; }", "requires a var binding"),
            ("temporary", "fn f() i64 { (Row { tag:1, count:1 }).tag = 2; return 0; }", "requires a var binding"),
            ("pointer", "struct P { ptr:*u8 } fn f() i64 { let x = P { ptr:0 }; return 0; }", "only support integer and bool fields"),
            ("slice", "struct P { view:[]u8 } fn f() i64 { let x = P { view:0 }; return 0; }", "only support integer and bool fields"),
            ("str", 'struct P { text:str } fn f() i64 { let x = P { text:"" }; return 0; }', "only support integer and bool fields"),
            ("scalar", "fn f() i64 { let x:i64 = Row { tag:1, count:1 }; return x; }", "record is not a scalar"),
            ("narrow", "fn f() i64 { let r = Row { tag:256, count:0 }; return 0; }", "does not fit u8"),
            ("nominal", "struct Alias { tag:u8, count:i16 } fn f() i64 { var r = Row { tag:1, count:1 }; r = Alias { tag:2, count:2 }; return 0; }", "record type mismatch"),
            ("too-large", "struct Fat { a:i64,b:i64,c:i64,d:i64,e:i64 } fn f() i64 { let r = Fat { a:1,b:2,c:3,d:4,e:5 }; return 0; }", "1..32 bytes"),
            ("argument", "fn f(r:Row) i64 { return r.tag; }", "record values are local only"),
            ("result", "fn f() Row { return Row { tag:1, count:2 }; }", "record values are local only"),
            ("nested", "struct A { row:Row } fn f() i64 { return 0; }", "nesting by value"),
        ):
            src = write(work, name, ROW + body + MAIN)
            assert diagnostic in run(CLI, "check", src, "--safe", code=1).stderr, name


if __name__ == "__main__":
    check()
    print("Local value records: checks passed")
