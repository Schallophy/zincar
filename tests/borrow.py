"""Call-site mutable borrow checks: native, LLVM, IR, diagnostics and IR shape."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import platform
import runpy
import os
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"
_semantic_entry = None
if __name__ == "__main__" and os.environ.get("ZINCAR_TEST_INSTALLED_SEMANTICS") == "1" and os.environ.get("ZINCAR_NO_NATIVE_DISPATCH") != "1":
    _semantic_module = runpy.run_path(str(ROOT / "tests/generic_functions.py"))
    # Validate/copy before any rejection workers start. The copy is read-only in use.
    _semantic_module["semantic_driver"]()
    _semantic_entry = _semantic_module["semantic_test_argv"]
MUT_FIXTURE = ROOT / "tests/fixtures/borrow-mut.zcr"
FIELDS_FIXTURE = ROOT / "tests/fixtures/borrow-fields.zcr"
TRY_FIXTURE = ROOT / "tests/fixtures/borrow-try.zcr"
METHODS_FIXTURE = ROOT / "tests/fixtures/methods.zcr"
BASE = (
    "struct S { x:i64 }\n"
    "struct B { y:i64 }\n"
    "struct Branch { inner:S }\n"
    "struct Box { left:S, right:Branch }\n"
    "fn wide(a: mut Box, b: mut S) i64 { return a.left.x + b.x; }\n"
    "fn wide_rev(a: mut S, b: mut Box) i64 { return a.x + b.left.x; }\n"
    "fn middle(a: mut Branch, b: mut S) i64 { return a.inner.x + b.x; }\n"
    "fn f(s: mut S, d:i64) i64 { s.x = s.x + d; return s.x; }\n"
    "fn both(a: mut S, b: mut S) i64 { a.x = a.x + 1; b.x = b.x + 2; return a.x + b.x; }\n"
    "fn g(s: S) i64 { return s.x; }\n"
)


def run(args, code=0, cwd=ROOT, env=None):
    if _semantic_entry is not None and cwd == ROOT and env is None:
        args = _semantic_entry(args)
    p = subprocess.run([str(a) for a in args], cwd=cwd, env=env,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == code, (args, p.returncode, p.stdout[:1000], p.stderr[:1000])
    return p


def write(work, name, source):
    path = work / (name + ".zcr")
    path.write_text(source, encoding="utf-8")
    return path


def check_rejections(work, check_cmd=None, raw_compiler=False, cwd=ROOT, env=None):
    if check_cmd is None:
        base = [CLI, "check"]
    else:
        base = list(check_cmd)
        if raw_compiler:
            base.append("--emit=ir")
    box = "Box { left:S { x:19 }, right:Branch { inner:S { x:20 } } }"
    local = "fn main() i64 { var p = " + box + "; return "
    cases = (
        ("duplicate-field", local + "both(mut p.left, mut p.left); }", "overlapping place"),
        ("whole-then-field", local + "wide(mut p, mut p.left); }", "overlapping place"),
        ("field-then-whole", local + "wide_rev(mut p.left, mut p); }", "overlapping place"),
        ("ancestor-field", local + "middle(mut p.right, mut p.right.inner); }", "overlapping place"),
        ("nested-field-conflict", local + "f(mut p.left, f(mut p.left, 1)); }", "overlapping place"),
        ("later-sibling-read", local + "f(mut p.left, p.right.inner.x); }", "mutably borrowed"),
        ("scalar-field", local + "f(mut p.left.x, 1); }", "inline record-valued fields"),
        ("field-type-mismatch", local + "f(mut p.right, 1); }", "record type mismatch"),
        ("readonly-field", local.replace("var p", "let p") + "f(mut p.left, 1); }", "read-only"),
        ("readonly-owner",
         "fn main() i64 { let s = S { x: 1 }; return f(mut s, 1); }",
         "read-only and cannot be mutably borrowed"),
        ("readonly-param",
         "fn h(s:S) i64 { return f(mut s, 1); } fn main() i64 { return 0; }",
         "read-only and cannot be mutably borrowed"),
        ("duplicate-owner",
         "fn main() i64 { var s = S { x: 1 }; return both(mut s, mut s); }",
         "already borrowed"),
        ("later-arg-read",
         "fn main() i64 { var s = S { x: 1 }; return f(mut s, s.x); }",
         "mutably borrowed and cannot be accessed"),
        ("later-arg-byvalue",
         "fn main() i64 { var s = S { x: 1 }; return f(mut s, g(s)); }",
         "mutably borrowed and cannot be accessed"),
        ("later-arg-borrow",
         "fn main() i64 { var s = S { x: 1 }; return f(mut s, both(mut s, mut s)); }",
         "already borrowed"),
        ("field-owner",
         "struct InnerBox { inner:S } fn h(b: mut InnerBox) i64 { return f(mut b.inner, 1); } fn main() i64 { return 0; }",
         "mutable borrow requires a named local record owner"),
        ("temporary-owner",
         "fn main() i64 { return f(mut S { x: 1 }, 1); }",
         "mutable borrow requires a named local record owner"),
        ("escape-let",
         "fn h(s: mut S) i64 { let c = s; return c.x; } fn main() i64 { var s = S { x: 1 }; return h(mut s); }",
         "mutably borrowed record cannot be copied"),
        ("escape-return",
         "fn h(s: mut S) S { return s; } fn main() i64 { var s = S { x: 1 }; return h(mut s).x; }",
         "mutably borrowed record cannot be copied"),
        ("escape-byvalue-arg",
         "fn h(s: mut S) i64 { return g(s); } fn main() i64 { var s = S { x: 1 }; return h(mut s); }",
         "mutably borrowed record cannot be copied"),
        ("escape-field-store",
         "struct InnerBox { inner:S } fn h(s: mut S, b: mut InnerBox) i64 { b.inner = s; return 0; } fn main() i64 { var s = S { x: 1 }; return 0; }",
         "mutably borrowed record cannot be copied"),
        ("reassign-borrow",
         "fn h(s: mut S) i64 { s = S { x: 4 }; return s.x; } fn main() i64 { var s = S { x: 1 }; return h(mut s); }",
         "cannot be reassigned"),
        ("bare-borrow-expression",
         "fn h(s: mut S) i64 { let b = mut s; return 0; } fn main() i64 { return 42; }",
         "only valid as a direct argument"),
        ("wrong-type",
         "fn main() i64 { var b = B { y: 1 }; return f(mut b, 1); }",
         "record type mismatch"),
        ("builtin-borrow",
         "fn main() i64 { var s = S { x: 1 }; return len(mut s); }",
         "cannot be passed to a built-in or FFI"),
        ("unknown-call",
         "fn main() i64 { var s = S { x: 1 }; return missing(mut s); }",
         "known ordinary Zincar function"),
        ("unsafe-param",
         "unsafe fn h(s: mut S) i64 { return s.x; } fn main() i64 { return 0; }",
         "ordinary safe Zincar function"),
        ("unsafe-call",
         "unsafe fn h(s:S) i64 { return s.x; } fn main() i64 { var s = S { x: 1 }; unsafe { return h(mut s); } }",
         "ordinary safe Zincar function"),
        ("generic-param",
         "fn h<T>(s: mut T) i64 { return 0; } fn main() i64 { return 42; }",
         "mutable borrow parameters require"),
        ("generic-call",
         "fn h<T>(x:T) T { return x; } fn main() i64 { var s = S { x: 1 }; return h(mut s); }",
         "ordinary safe Zincar function"),
        ("method-missing-borrow",
         "fn main() i64 { var s = S { x: 1 }; return s.f(1); }",
         "requires a mutable borrow argument"),
        ("method-overlap",
         local + "(mut p).wide(mut p.left); }",
         "overlapping place"),
        ("method-readonly",
         "fn main() i64 { let s = S { x: 1 }; return (mut s).f(1); }",
         "read-only and cannot be mutably borrowed"),
        ("method-borrowed-copy",
         "fn h(s: mut S) i64 { return s.g(); } fn main() i64 { var s = S { x: 1 }; return h(mut s); }",
         "mutably borrowed record cannot be copied"),
    )
    def check_case(case):
        name, source, message = case
        path = write(work, name, BASE + source)
        for flags in ((), ("--safe",), ("--safe", "--opt")):
            p = run(base + [str(path), *flags], code=1, cwd=cwd, env=env)
            assert not p.stdout and message in p.stderr, (name, flags, p.stderr)
        return name

    # First exercise the public launcher serially, so a clean standalone run
    # prepares its toolchain before concurrent read-only compiler requests.
    print("rejected", check_case(cases[0]))
    with ThreadPoolExecutor(max_workers=3) as pool:
        for name in pool.map(check_case, cases[1:]):
            print("rejected", name)


def compiler_path():
    names = [".build/test/zincar1"]
    if sys.platform == "darwin" and platform.machine() == "arm64":
        names.append(".build/zincar1.aarch64")
    else:
        names.append(".build/zincar1")
    for rel in names:
        path = ROOT / rel
        if path.exists():
            return path
    return None


def emit_ir(cwd, compiler, source, work, target=None, env=None, safe=True, flags=()):
    args = [str(compiler), Path(source).as_posix(), "--emit=ir", *flags]
    if safe:
        args.append("--safe")
    lib = Path(cwd).resolve() / "lib"
    if lib.is_dir():
        args.append("--stdlib-root=" + lib.as_posix())
    if target is not None:
        args.append("--target=" + target)
    p = run(args, cwd=cwd, env=env)
    return p.stdout


def run_ir(cwd, compiler, source, work, target=None, env=None, flags=()):
    ir = emit_ir(cwd, compiler, source, work, target, env, flags=flags)
    irfile = work / (Path(source).stem + (("-" + target) if target else "") + ".ir")
    irfile.write_text(ir, encoding="utf-8")
    run([sys.executable, "-B", "-m", "ir.interp", str(irfile)], cwd=cwd, env=env, code=42)
    print("IR interpreter", Path(source).name, target or "host", "=> 42")
    return irfile


def check_ir_shape(cwd, compiler, work, env=None):
    source = write(work, "ir-shape", """
struct S { x:i64, y:i64 }
fn bump(s: mut S, d:i64) i64 {
    s.x = s.x + d;
    s.y = s.y + 1;
    return s.x;
}
fn main() i64 {
    var s = S { x: 37, y: 0 };
    bump(mut s, 2);
    bump(mut s, 3);
    return s.x;
}
""")
    ir = emit_ir(cwd, compiler, source, work, env=env, flags=("--no-opt",))
    body = ir.split("fn bump(", 1)[1].split("\n\nfn ", 1)[0]
    assert "alloca" not in body, body
    assert "load[p0" in body or "load2[p0" in body, body
    assert "store[p0" in body or "store[p0" in body, body
    main = ir.split("fn main(", 1)[1]
    calls = re.findall(r"call bump\(([^,]+),", main)
    assert len(calls) == 2 and calls[0] == calls[1], calls
    assert main.count("alloca") == 2, main
    assert "mem_alloc" not in ir and "syscall" not in ir, ir
    irfile = work / "ir-shape.ir"
    irfile.write_text(ir, encoding="utf-8")
    run([sys.executable, "-B", "-m", "ir.interp", str(irfile)], cwd=cwd, env=env, code=42)
    print("IR shape: callee has no record copy/alloca; caller passes one owner address")


def check_field_shape(cwd, compiler, work, target=None, env=None):
    source = write(work, "field-shape", BASE + """
fn main() i64 {
    var p = Box { left:S { x:19 }, right:Branch { inner:S { x:20 } } };
    return both(mut p.left, mut p.right.inner);
}
""")
    ir = emit_ir(cwd, compiler, source, work, target=target, env=env, flags=("--no-opt",))
    main = ir.split("fn main(", 1)[1]
    args = re.search(r"call both\(([^,]+), ([^)]+)\)", main)
    assert args is not None, main
    left, right = [arg.strip() for arg in args.groups()]
    assert left != right and "mem_alloc" not in ir and "syscall" not in ir, ir
    assert re.search(rf"(?m)^\s*{re.escape(right)} = {re.escape(left)} \+ 8$", main), main
    # Five source allocations: Pair literal, its three nested literals and
    # Pair binding. The projected call consumes addresses only.
    assert main.count("alloca") == 5, main
    print("IR shape: field loans are one slot each with no copies or extra storage")


def exercise(work, cwd=ROOT, env=None):
    check_rejections(work, cwd=cwd, env=env)
    for flags in ((), ("--safe",), ("--safe", "--opt")):
        exe = work / "borrow-mut"
        run([CLI, "build", MUT_FIXTURE, *flags, "-o", exe], cwd=cwd, env=env)
        run([exe], cwd=cwd, env=env, code=42)
    print("native default/checked/optimized borrow-mut.zcr => 42")
    for flags in (("--safe",), ("--safe", "--opt")):
        exe = work / "borrow-try"
        run([CLI, "build", TRY_FIXTURE, *flags, "-o", exe], cwd=cwd, env=env)
        run([exe], cwd=cwd, env=env, code=42)
    print("native checked/propagation borrow-try.zcr => 42")
    for flags in (("--safe",), ("--safe", "--opt")):
        exe = work / "borrow-fields"
        run([CLI, "build", FIELDS_FIXTURE, *flags, "-o", exe], cwd=cwd, env=env)
        run([exe], cwd=cwd, env=env, code=42)
    print("native checked/optimized borrow-fields.zcr => 42")
    for flags in ((), ("--safe",), ("--safe", "--opt")):
        exe = work / "methods"
        run([CLI, "build", METHODS_FIXTURE, *flags, "-o", exe], cwd=cwd, env=env)
        run([exe], cwd=cwd, env=env, code=42)
    print("native default/checked/optimized methods.zcr => 42")

    if shutil.which("clang") and sys.platform != "win32":
        for fixture, modes in ((MUT_FIXTURE, (("--safe", "--backend=llvm"),
                                               ("--safe", "--backend=llvm", "--opt"))),
                               (TRY_FIXTURE, (("--safe", "--backend=llvm"),
                                              ("--safe", "--backend=llvm", "--opt")))):
            for flags in modes:
                exe = work / (fixture.stem + "-llvm")
                run([CLI, "build", fixture, *flags, "-o", exe], cwd=cwd, env=env)
                run([exe], cwd=cwd, env=env, code=42)
        print("LLVM default/optimized borrow fixtures => 42")
        for flags in (("--safe", "--backend=llvm"),
                      ("--safe", "--backend=llvm", "--opt")):
            exe = work / "methods-llvm"
            run([CLI, "build", METHODS_FIXTURE, *flags, "-o", exe], cwd=cwd, env=env)
            run([exe], cwd=cwd, env=env, code=42)
        print("LLVM checked/optimized methods.zcr => 42")

    cc = compiler_path()
    assert cc is not None, "IR check needs .build/test/zincar1 (run the test suite first)"
    for fixture in (MUT_FIXTURE, TRY_FIXTURE):
        run_ir(cwd, cc, fixture, work, env=env)
    run_ir(cwd, cc, METHODS_FIXTURE, work, env=env)
    run_ir(cwd, cc, METHODS_FIXTURE, work, env=env, flags=("--opt",))
    for flags in (("--no-opt",), ("--opt",)):
        run_ir(cwd, cc, FIELDS_FIXTURE, work, env=env, flags=flags)
    check_ir_shape(cwd, cc, work, env=env)
    check_field_shape(cwd, cc, work, env=env)

    # C ABI rejects borrowed record parameters like every record value.
    cabi = write(work, "cabi", "struct S { x:i64 }\nexport \"C\" fn bridge(s: mut S) i64 { return s.x; }\n")
    stderr = run([CLI, "emit-c-abi", cabi], code=1, cwd=cwd, env=env).stderr
    assert "C ABI does not accept record values" in stderr, stderr
    print("rejected C ABI borrowed record parameter")

    # Contextual spelling: an ordinary identifier named mut remains usable.
    contextual = write(work, "contextual", "fn main() i64 { let mut = 40; return mut + 2; }\n")
    for flags in ((), ("--safe",)):
        exe = work / "contextual"
        run([CLI, "build", contextual, *flags, "-o", exe], cwd=cwd, env=env)
        run([exe], cwd=cwd, env=env, code=42)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="zincar-borrow-") as directory:
        exercise(Path(directory))
        print("Call-site mutable borrow: checks passed")
