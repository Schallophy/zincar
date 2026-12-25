"""Black-box tests for Zincar checked generic functions on Linux x86-64."""
from collections import Counter
from pathlib import Path
import atexit
import json
import os
import re
import runpy
import shutil
import struct
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parent.parent
CLI = ROOT / "bin/zincar"
COMPILER = ROOT / ".build/zincar1"
FIRST = ROOT / "tests/fixtures/generics-first.zcr"
FIRST_OR = """
fn first_or<T>(xs: readonly T[], fallback: T) T {
    let view: readonly T[] = xs;
    if (len(view) == 0) { return fallback; }
    let first: T = view[0];
    return first;
}
"""
MAIN = "fn main() i64 { return 42; }\n"

_semantic_install = None
_semantic_checked = False
_semantic_driver = None
_semantic_counts = Counter()


def report_semantic_entry():
    if _semantic_counts:
        print(f"semantic CLI calls: installed={_semantic_counts['installed']} "
              f"source={_semantic_counts['source']}", flush=True)


if os.environ.get("ZINCAR_TEST_INSTALLED_SEMANTICS") == "1":
    atexit.register(report_semantic_entry)


def semantic_driver():
    """Validate the installed public CLI once for these semantic fixtures."""
    global _semantic_install, _semantic_checked, _semantic_driver
    if _semantic_checked:
        return _semantic_driver
    _semantic_checked = True
    launcher = runpy.run_path(str(CLI))
    host = launcher["host_target"]()
    if host not in launcher["NATIVE_TARGETS"]:
        return None
    cache = ROOT / ".build"
    manifest_path = cache / launcher["NATIVE_MANIFEST"]
    if not manifest_path.exists():
        print("semantic CLI: no standalone installation; using source entry", flush=True)
        return None
    pinned = manifest_path.read_bytes()
    driver, state, detail = launcher["validate_native_driver"](ROOT, cache, host)
    if state != "ok" or driver is None:
        raise AssertionError(f"semantic CLI installation {state}: {detail}")
    expected = json.loads(pinned)["tool"]
    _semantic_install = tempfile.TemporaryDirectory(prefix="zincar-semantic-install-")
    executable = Path(_semantic_install.name) / "zincar"
    shutil.copy2(driver, executable)
    if (manifest_path.read_bytes() != pinned or
            executable.stat().st_size != expected["size"] or
            launcher["_native_sha256"](executable) != expected["sha256"]):
        raise AssertionError("semantic CLI installation changed while copying")
    _semantic_driver = executable
    print("semantic CLI: validated installed standalone release executable", flush=True)
    return _semantic_driver


def semantic_argv(args):
    # This module and its importers exercise language semantics, not the
    # source launcher's cache/bootstrap/project contract. Preserve the source
    # entry for all unsupported or non-native commands rather than retrying
    # a failed native command through a different implementation.
    if (os.environ.get("ZINCAR_TEST_INSTALLED_SEMANTICS") != "1" or
            os.environ.get("ZINCAR_NO_NATIVE_DISPATCH") == "1" or
            len(args) < 3 or Path(args[0]) != CLI or
            args[1] not in ("build", "check", "emit-c-abi") or str(args[2]).startswith("-")):
        return args
    emit_abi = args[1] == "emit-c-abi"
    if emit_abi and sum(flag in ("--backend=native", "--backend=llvm") for flag in args[3:]) != 1:
        return args
    i = 3
    while i < len(args):
        flag = str(args[i])
        if flag in ("-o", "--module-source"):
            if i + 1 >= len(args):
                return args
            i += 2
            continue
        if emit_abi and flag == "--backend=llvm":
            i += 1
            continue
        if (flag not in ("--safe", "--raw", "--opt", "--no-opt", "--stack=compiler",
                         "--backend=native", "--target=linux-x86_64") and
                not flag.startswith("--module-source=")):
            return args
        i += 1
    driver = semantic_driver()
    if driver is None:
        return args
    return (driver, *args[1:], "--stdlib-root=" + str(ROOT / "lib"))


def semantic_test_argv(args):
    argv = semantic_argv(args)
    if os.environ.get("ZINCAR_TEST_INSTALLED_SEMANTICS") == "1" and Path(args[0]) == CLI:
        _semantic_counts["source" if argv is args else "installed"] += 1
    return argv


def run(*args, code=0):
    argv = semantic_test_argv(args)
    p = subprocess.run(argv, cwd=ROOT, capture_output=True, text=True, timeout=90)
    assert p.returncode == code, (args, p.returncode, p.stdout[:1000], p.stderr[:1000])
    return p


def write(work, name, source):
    path = work / (name + ".zcr")
    path.write_text(source, encoding="utf-8")
    return path


def positive(work, name, source, modules=()):
    path = write(work, name, source)
    cli_flags = [arg for module in modules
                 for arg in ("--module-source", str(module))]
    ir_flags = ["--module-source=" + str(module) for module in modules]
    for options in ((), ("--safe",), ("--safe", "--opt")):
        exe = work / (name + "-" + str(len(options)))
        run(CLI, "build", path, *options, *cli_flags, "-o", exe)
        assert not run(exe, code=42).stderr
    ir = run(COMPILER, path, "--safe", "--emit=ir", "--no-opt", *ir_flags).stdout
    irfile = work / (name + ".ir")
    irfile.write_text(ir, encoding="utf-8")
    assert run(work/"roundtrip", irfile).stdout == ir, name

    # The frozen Python referee only parses word-only function names. Rename
    # dotted fn/call identifiers injectively in the test copy, never data.
    def rename(m):
        sym = m[2]
        if "." not in sym:
            return m[0]
        new = "proto_" + sym.encode().hex()
        assert new not in ir
        return m[1] + new

    compatible = re.sub(r"(?m)^((?:fn |  (?:t\d+ = )?call ))([\w.]+)(?=\()", rename, ir)
    ref = work / (name + ".ref.ir")
    ref.write_text(compatible, encoding="utf-8")
    run(sys.executable, "-B", "-m", "ir.interp", ref, code=42)
    print(f"ok {name}: default/checked/optimized/IR => 42")
    return ir


def reject(work, name, source, *messages):
    path = write(work, name, source)
    base = run(CLI, "check", path, code=1)
    safe = run(CLI, "check", path, "--safe", "--opt", code=1)
    assert base.stderr == safe.stderr and not (base.stdout or safe.stdout), name
    for message in messages:
        assert message in base.stderr, (name, message, base.stderr)
    print("rejected", name, messages[0])
    return base.stderr


def platforms(work, source):
    asm = run(CLI, "emit-elf-asm", source, "--safe", "--no-opt").stdout
    assert asm.count("gen.first_or.i16:") == 1 and ".globl gen." not in asm
    if shutil.which("as") and shutil.which("ld") and shutil.which("nm"):
        program = work / "first.s"
        program.write_text(asm, encoding="utf-8")
        run("as", "--64", program, "-o", work/"first.o")
        assert "gen." not in run("nm", "-g", work/"first.o").stdout
        run("ld", "-static", "-e", "_start", "-o", work/"system", work/"first.o")
        run(work/"system", code=42)
        print("ok Linux system assembler/linker => 42")
    llvm = run(COMPILER, source, "--safe", "--emit=llvm", "--no-opt").stdout
    assert 'define internal i64 @"gen.first_or.i16"' in llvm
    assert 'define i64 @"zcr_main"' in llvm
    if shutil.which("clang"):
        llpath = work/"first.ll"
        llpath.write_text(llvm, encoding="utf-8")
        run("clang", "-c", "-O0", llpath, "-o", work/"first-llvm.o")
        if shutil.which("nm"):
            local = run("nm", work/"first-llvm.o").stdout
            assert "gen.first_or.i16" in local, local
            assert "gen." not in run("nm", "-g", work/"first-llvm.o").stdout
        run(CLI, "build", source, "--safe", "--backend=llvm", "--opt", "-o", work/"llvm")
        run(work/"llvm", code=42)
        print("ok Linux LLVM backend => 42; generic instance symbols are private")
    else:
        print("LLVM IR emitted with private instance linkage; clang unavailable")
    for target in ("macos-aarch64", "macos-x86_64", "windows-x86_64"):
        out = work / target
        run(CLI, "build", source, "--safe", "--opt", "--target="+target, "-o", out)
        data = out.read_bytes()
        if target.startswith("windows"):
            assert data[:2] == b"MZ"
            pe = struct.unpack_from("<I", data, 0x3c)[0]
            assert data[pe:pe+6] == bytes((80, 69, 0, 0, 100, 134)), target
        else:
            assert struct.unpack_from("<II", data) == (
                0xfeedfacf, 0x0100000c if target.endswith("aarch64") else 0x01000007), target
        print(f"cross-built {target}, not executed")


def check(work):
    run(CLI, "build", "compiler/irprint.zcr", "--raw", "--stack=compiler", "-o", work/"roundtrip")
    ir = positive(work, "first", FIRST.read_text(encoding="utf-8"))
    syms = Counter(re.findall(r"^fn (gen\.[^(]+)\(", ir, re.M))
    assert syms == Counter("gen.first_or.i16 gen.first_or.u16 gen.first_or.u8 "
                           "gen.relay.i16 gen.relay.u16".split()), syms
    assert ir.count("call gen.first_or.i16(") == 4 and ir.count("call gen.first_or.") == 6
    assert ir == run(COMPILER, work/"first.zcr", "--safe", "--emit=ir", "--no-opt").stdout
    platforms(work, work/"first.zcr")

    positive(work, "local_domains", """
fn size_and_keep<T>(xs: readonly T[], fallback: T) i64 {
    let view: readonly T[] = xs[0..len(xs)];
    var val: T = fallback;
    switch (len(view)) {
        case 0 { return 0; }
        default { val = view[0]; }
    }
    let scratch: [sizeof(T)]u8 = [];
    if (val != fallback) { return 0; }
    return len(scratch);
}
fn main() i64 {
    let a: [1]i8 = [-1]; let b: [1]i16 = [-2];
    let c: [1]i32 = [-3]; let d: [1]i64 = [-4];
    let e: [1]u8 = [1]; let f: [1]u16 = [2];
    let g: [1]u32 = [3]; let h: [1]u64 = [4];
    let i: [1]bool = [true]; let j: [1]str = ["s"];
    let dp: i64 = -4;
    return size_and_keep(a, -1) + size_and_keep(b, -2)
        + size_and_keep(c, -3) + size_and_keep(d, dp)
        + size_and_keep(e, 1) + size_and_keep(f, 2)
        + size_and_keep(g, 3) + size_and_keep(h, 4)
        + size_and_keep(i, true) + size_and_keep(j, "s") + 3;
}
""")
    rec = positive(work, "recursive", """
fn main() i64 { let a: [4]i16 = [9, 10, 13, 42]; return last(a, 3); }
fn last<T>(a: readonly T[], n: i64) T {
    if (n == 0) { return a[0]; }
    return last(a[1..len(a)], n - 1);
}
""")
    assert rec.count("fn gen.last.i16(") == 1 and rec.count("call gen.last.i16(") == 2
    mutual = positive(work, "finite_recursion", """
fn lead<T>(x: T, n: i64) i64 {
    if (n == 0) { return 42; } else { return follow(true, n - 1); }
}
fn follow<U>(x: U, n: i64) i64 {
    if (n == 0) { return 42; } else { return lead(0, n - 1); }
}
fn main() i64 { let word: i16 = 7; return lead(word, 5); }
""")
    assert set(re.findall(r"^fn (gen\.[^(]+)\(", mutual, re.M)) == {
        "gen.lead.i16", "gen.lead.i64", "gen.follow.bool"}
    positive(work, "all_return", """
enum M { Found(i64), Miss }
fn answer<T>(x: T, m: i64) i64 {
    switch (m) {
        case 0 { match (M.Found(42)) {
            case Found(n) { return n; }
            case Miss() { return -1; }
        } }
        default { return 42; }
    }
}
fn main() i64 { return answer(1, 0); }
""")
    positive(work, "literal_type", FIRST_OR + """
fn id<T>(x: T) T { return x; }
fn pick<T>(fallback: T, xs: readonly T[]) T { if (len(xs) == 0) { return fallback; } return xs[0]; }
fn main() i64 {
    let empty: readonly i16[] = 0;
    if (!id(true)) { return 1; }
    if (pick(-10, empty) != -10) { return 2; }
    return first_or("*", 0) + id(0);
}
""")
    positive(work, "concrete_literal_parity", FIRST_OR + """
fn fallback_str(s: readonly str[], value: str) str {
    if (len(s) == 0) { return value; }
    return s[0];
}
fn fallback_u8(s: readonly u8[], value: u8) u8 {
    if (len(s) == 0) { return value; }
    return s[0];
}
fn main() i64 {
    let a: [1]str = ["live"];
    let b: readonly str[] = 0;
    if (first_or(a, 0) != fallback_str(a, 0)) { return 1; }
    if (first_or(b, 0) != 0 || fallback_str(b, 0) != 0) { return 2; }
    let bytes: readonly u8[] = 0;
    unsafe {
        if (first_or(bytes, 298.trunc_u8()) != 42) { return 3; }
        if (first_or(bytes, 298.trunc_u8()) != fallback_u8(bytes, 298.trunc_u8())) { return 4; }
    }
    return 42;
}
""")
    # Each sizeof contributes one nested bound. The old lowering revisited
    # both branches of each recursion; forty levels are not a timing test
    # near its boundary. Three types check that no concrete cache entry
    # survives into a later validation pass or emitted instance.
    nested = "T"
    for _ in range(40):
        nested = ("[sizeof(" + nested + ")]u8")
    positive(work, "nested_sizeof", f"""
fn amount<T>(x: T) i64 {{
    let sized: {nested} = [];
    return len(sized);
}}
fn main() i64 {{
    let a: u8 = 1; let b: u16 = 2; let c: str = "three";
    if (amount(a) != 1 || amount(b) != 2 || amount(c) != 8) {{ return 1; }}
    return 42;
}}
""")
    positive(work, "argument_once", FIRST_OR + """
var counter: i64 = 0;
fn tick() i16 { counter = counter + 1; return 1; }
fn main() i64 {
    let xs: [1]i16 = [41];
    let answer = first_or(xs, tick());
    return answer + counter;
}
""")
    write(work, "left", "module left;\npub " + FIRST_OR.lstrip())
    write(work, "right", "module right;\npub " +
          FIRST_OR.lstrip().replace("return first;", "return fallback;"))
    both = positive(work, "modules", """
use left
use right
fn main() i64 {
    let xs: [1]u8 = [40];
    return left::first_or(xs, 0) + right::first_or(xs, 2);
}
""".lstrip(), (work / "left.zcr", work / "right.zcr"))
    assert "fn gen.mod.left.first_or.u8(" in both and "fn gen.mod.right.first_or.u8(" in both

    unit = write(work, "unused_equal", 'fn main() i64 { if ("same" == "same") { return 42; } return 1; }\n')
    pristine = run(COMPILER, unit, "--emit=ir", "--no-opt").stdout
    old = unit.read_text(encoding="utf-8")
    # Temporary strings, labels and symbols created for validity checks must
    # neither leak to output nor perturb ordinary codegen symbol numbering.
    unit.write_text(old + FIRST_OR + """
var saved: i64 = 0;
fn extra<T>(x:T) T { if ("temp" == "entry" || saved) { return x; } return x; }
""", encoding="utf-8")
    checked = run(COMPILER, unit, "--emit=ir", "--no-opt").stdout
    assert "gen." not in checked and "temp" not in checked
    unit.write_text(old + FIRST_OR + """
fn extra<T>(x:T) T { if ("temp" == "entry") { return x; } return x; }
""", encoding="utf-8")
    assert pristine == run(COMPILER, unit, "--emit=ir", "--no-opt").stdout
    print("ok unused checked templates are absent and ordinary IR is byte-identical")

    def bad(name, code, *messages):
        return reject(work, name, code, *messages)

    bad("unused_unknown", "fn latent<T>(x:T) T { return no_such_name; }\n" + MAIN,
        "undefined variable no_such_name", "note: checking latent<i8>")
    bad("unused_partial", "fn latent<T>(x:T) T { return x + 1; }\n" + MAIN,
        "cannot return i64 from a function returning i8", "note: checking latent<i8>")
    bad("unused_narrow", "fn latent<T>(x:T) T { return 256; }\n" + MAIN,
        "does not fit i8", "note: checking latent<i8>")
    bad("unused_nested", FIRST_OR + "fn latent<T>(xs:readonly T[], val:i16) T { return first_or(xs, val); }\n" + MAIN,
        "conflicting T at argument 2", "note: checking latent<i8>", "note: inferring first_or declared at")
    bad("bare_return", "fn latent<T>(x:T) T { return; }\n"+MAIN,
        "a generic function must return a value")
    bad("flow_fall", "fn latent<T>(x:T) T { if (1) { return x; } }\n"+MAIN,
        "a generic function must return a value on all paths")
    bad("switch_break", "fn latent<T>(x:T) T { switch (1) { case 1 { break; } default { return x; } } }\n"+MAIN,
        "a generic function must return a value on all paths")
    bad("unsafe_block", "fn latent<T>(x:T) T { unsafe { return x; } }\n"+MAIN,
        "unsafe blocks are not supported in generic functions")
    bad("generic_pointer", "fn latent<T>(x:*T) T { return x; }\n"+MAIN,
        "pointers to type parameters are not supported")
    bad("generic_array", "fn latent<T>(x:T) T { let a:[1]T = []; return x; }\n"+MAIN,
        "fixed arrays cannot have a generic element type")
    private = write(work, "private", "module private;\n" + FIRST_OR)
    private_main = write(work, "private_import", 'use private\nfn main() { return private::first_or("*", 0); }')
    assert "module symbol is private" in run(CLI, "check", private_main,
                                             "--module-source", str(private), code=1).stderr
    bad("sign", FIRST_OR+"fn main() { let x:[1]i16=[]; let y:u16=0; return first_or(x,y); }",
        "conflicting T at argument 2: expected i16, got u16")
    bad("range", FIRST_OR+"fn main() { let x:[1]u8=[]; return first_or(x,256); }",
        "integer literal 256 does not fit u8")
    bad("non_null_str", FIRST_OR + 'fn main() { let x: [1]str = ["a"]; return first_or(x, 1); }',
        "a str type argument accepts only the integer literal 0")
    bad("unsafe_str", FIRST_OR + 'fn main() { let x: [1]str = ["a"]; unsafe { return first_or(x, 1); } }',
        "a str type argument accepts only the integer literal 0")
    bad("bool_conflict", FIRST_OR + "fn main() { let x: [1]u8 = [0]; return first_or(x, false); }",
        "conflicting T at argument 2: expected u8, got bool")
    bad("not_view", FIRST_OR+"fn main() { return first_or(42,0); }",
        "expected a typed array, view or string literal for T[]")
    bad("arity", FIRST_OR+"fn main() { return first_or(42); }", "generic function first_or requires 2 arguments")
    bad("ret_only", "fn make<T>() T { return 0; }\n"+MAIN, "cannot infer the type parameter")
    bad("two_params", "fn second<T,U>(a:T,b:U) U { return b; }\n"+MAIN, "expected one type parameter")
    bad("enum_arg", "enum E { Empty } fn id<T>(x:T) T { return x; } fn main() { return id(E.Empty()); }",
        "T requires a known scalar argument")
    bad("unsafe_fn", "unsafe fn id<T>(x:T) T { return x; }\n"+MAIN, "unsafe functions and main cannot be generic")
    bad("raw_builtin", "fn bad<T>(x:T) i64 { return get8(x); }\n"+MAIN, "raw built-in")
    bad("shadow", "fn id<i32>(x:i32) i32 { return x; }\n"+MAIN, "cannot shadow a known type")
    bad("main", "fn main<T>(x:T) T { return x; }", "unsafe functions and main cannot be generic")
    # Function metadata is input-sized. Requesting a concrete instance is
    # permitted even after the former 1024-row aggregate boundary.
    full = "".join(f"fn q{i}() {{ return 0; }}\n" for i in range(1100))
    positive(work, "specialize_after_old_function_limit",
             full + FIRST_OR
             + "fn main() { let x:[1]u8=[42]; return first_or(x,0); }")

    # relay's deferred body requests leaf after an unrelated instance is
    # queued. Exercise that path on either side of the former aggregate limit.
    def nested_capacity(prefix):
        return "".join(f"fn q{i}() {{ return 0; }}\n" for i in range(prefix)) + """
fn leaf<T>(x: T) T { return x; }
fn relay<T>(x: T) T { return leaf(x); }
fn wrap<T>(x: T) T { return x; }
fn unrelated<T>(x: T) T { return x; }
fn main() i64 {
    let result = wrap(relay(42));
    let other = unrelated(true);
    return result;
}
"""
    positive(work, "nested_specialization_at_old_limit", nested_capacity(1015))
    positive(work, "nested_specialization_over_old_limit", nested_capacity(1016))

    # A genuine type error still keeps the innermost-to-outermost inference
    # notes after an unrelated specialization has already been requested.
    bad_call = nested_capacity(1100).replace(
        "fn main() i64 {",
        "fn pair<T>(a: T, b: T) T { return a; }\nfn main() i64 {",
    ).replace(
        "    let result = wrap(relay(42));\n    let other = unrelated(true);",
        "    let other = unrelated(true);\n"
        "    let left: i16 = 1;\n"
        "    let right: u16 = 2;\n"
        "    let result = wrap(relay(pair(left, right)));",
    )
    diagnostic = bad("nested_specialization_type_error", bad_call,
                     "conflicting T at argument 2",
                     "note: inferring pair declared at",
                     "note: inferring relay declared at",
                     "note: inferring wrap declared at")
    ordered = [diagnostic.index(f"inferring {name} declared at")
               for name in ("pair", "relay", "wrap")]
    assert ordered == sorted(ordered) and "unrelated" not in diagnostic, diagnostic


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="zincar-generics-") as tmp:
        check(Path(tmp))
    print("Generic functions: checks passed")
