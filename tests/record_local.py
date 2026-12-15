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
            call_exe = work / ("fn-" + str(n))
            run(CLI, "build", ROOT / "tests/fixtures/record-fn.zcr", *flags, "-o", call_exe)
            run(call_exe, code=42)
        for target in ("macos-aarch64", "windows-x86_64"):
            run(CLI, "build", fixture, "--target=" + target, "--safe", "-o", work / target)
            run(CLI, "build", ROOT / "tests/fixtures/record-fn.zcr", "--target=" + target, "--safe", "-o", work / (target + "-fn"))
        module = work / "model.zcr"
        exported = 'module model; pub struct Row { n:i64 } pub fn update(r:self::Row) self::Row { return self::Row { n:r.n+2 }; }'
        module.write_text(exported)
        client = write(work, "client", 'import "model.zcr";\nfn main() i64 { return model::update(model::Row { n:40 }).n; }')
        run(CLI, "build", client, "--safe", "-o", work / "module-exe")
        run(work / "module-exe", code=42)
        module.write_text(exported.replace("pub struct", "struct"))
        client.write_text('import "model.zcr";\nfn main() i64 { return 42; }')
        assert "public signature cannot expose a private record" in run(CLI, "check", client, "--safe", code=1).stderr

        cabi = write(work, "cabi", ROW + 'export "C" fn bridge(r:Row) i64 { return r.tag; }')
        assert "C ABI does not accept record values" in run(CLI, "emit-c-abi", cabi, code=1).stderr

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
            ("immutable-param", "fn f(r:Row) i64 { r.tag = 1; return r.tag; }", "requires a var binding"),
            ("bare-return", "fn f() Row { return; }", "missing record return value"),
            ("partial-if", "fn f(p:bool) Row { if (p) { return Row { tag:1,count:2 }; } }", "record function may not fall through"),
            ("fallthrough", "fn f() Row {}", "record function may not fall through"),
            ("decl-borrow", "struct S { s:str } fn f(a:S) i64 { return 1; }", "only support integer and bool fields"),
            ("bad-call", "fn f(r:Row) i64 { return r.tag; } fn g() i64 { return f(1); }", "record type mismatch"),
            ("nested", "struct A { row:Row } fn f() i64 { return 0; }", "nesting by value"),
        ):
            src = write(work, name, ROW + body + MAIN)
            assert diagnostic in run(CLI, "check", src, "--safe", code=1).stderr, name


if __name__ == "__main__":
    check()
    print("Local value records: checks passed")
