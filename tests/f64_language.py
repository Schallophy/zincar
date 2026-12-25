"""First ordinary scalar f64/f32 slices: actual native and LLVM driver entry points."""
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
import os
import platform
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "bin/zincar"
F32_TYPED = ROOT / "tests/fixtures/f32/typed.zcr"
F32_FSTRING = ROOT / "tests/fixtures/fstring_f32.zcr"
F32_FSTRING_OUT = (
    b"0.33333334\n"
    b"4.2\n"
    b"-0 inf -inf nan\n"
    b"3.4028235e+38 -3.4028235e+38 1e-45\n"
    b"10000\n"
    b"bits=1065353216 back=1\n"
    b"half=0.5 paren=9\n"
    b"0.0001 1e-05 100000000\n"
    b"-1.28031695e-36 -0.000106920765\n"
    b"{x}=1\n"
    b"ABorder=1:1:0.5\n"
    b"0.33333334 0.5\n"
)
F32_TRAPS = tuple(ROOT / "tests/fixtures/f32" / name for name in (
    "trap_nan.zcr", "trap_pos_overflow.zcr", "trap_neg_overflow.zcr", "trap_inf.zcr"))
WINDOWS_CLI = None
WINDOWS_COMPILER = None
WINDOWS_ENV = None
_semantic_entry = None


def configure_windows(root, cli, compiler, env):
    """Use the same matrix with the source-installed Win64 tools."""
    global ROOT, DRIVER, F32_TYPED, F32_FSTRING, F32_TRAPS
    global WINDOWS_CLI, WINDOWS_COMPILER, WINDOWS_ENV
    ROOT = Path(root).resolve(strict=True)
    DRIVER = ROOT / "bin/zincar.cmd"
    F32_TYPED = ROOT / "tests/fixtures/f32/typed.zcr"
    F32_FSTRING = ROOT / "tests/fixtures/fstring_f32.zcr"
    F32_TRAPS = tuple(F32_TYPED.parent / path.name for path in F32_TRAPS)
    WINDOWS_CLI = tuple(cli)
    WINDOWS_COMPILER = Path(compiler).resolve(strict=True)
    WINDOWS_ENV = dict(env)


def executable(work, name):
    return work / (name + (".exe" if WINDOWS_CLI else ""))


def checkout_arg(path):
    path = Path(path)
    if not path.is_absolute():
        path = ROOT / path
    return str(path.resolve().relative_to(ROOT))


def run(*args):
    if WINDOWS_CLI and args[0] == DRIVER:
        operation = args[1]
        if operation == "build":
            # The POSIX CLI accepts flags before the entry; the Windows
            # launcher expects the source first and checkout-relative paths.
            source, flags = args[-1], list(args[2:-1])
            output = flags.index("-o") + 1
            flags[output] = checkout_arg(flags[output])
        else:
            source, flags = args[2], list(args[3:])
        args = (*WINDOWS_CLI, operation, checkout_arg(source), *flags)
    elif WINDOWS_COMPILER and Path(args[0]) == WINDOWS_COMPILER:
        args = (WINDOWS_COMPILER, checkout_arg(args[1]), *args[2:],
                "--stdlib-root=" + (ROOT / "lib").as_posix(),
                "--source-cwd=" + ROOT.as_posix() + "/")
    elif _semantic_entry is not None and args[0] == DRIVER:
        # The installed CLI takes the entry before its flags; the legacy
        # float matrix puts build flags first. Keep unsupported LLVM builds
        # and cross-target commands on their original source entry.
        ordered = (*args[:2], args[-1], *args[2:-1]) if args[1] == "build" else args
        resolved = _semantic_entry(ordered)
        if resolved is not ordered:
            args = resolved
    return subprocess.run(args, cwd=ROOT, env=WINDOWS_ENV, capture_output=True, timeout=120)


def compiler_tool():
    return WINDOWS_COMPILER or ROOT / ".build/test/zincar1"


def check_target(path, target):
    if WINDOWS_CLI and target != "windows-x86_64":
        # The Windows launcher only accepts its own target; the installed
        # compiler itself exercises the same cross-target front end.
        p = run(compiler_tool(), checkout_arg(path), "--emit=ir", f"--target={target}", "--safe")
        assert p.returncode == 0 and p.stdout and not p.stderr, (target, p)
    else:
        p = run(DRIVER, "check", path, f"--target={target}")
        assert (p.returncode, p.stdout, p.stderr) == (0, b"", b""), (target, p)


def reject_cabi(path, target, backend, message):
    if WINDOWS_CLI and target != "windows-x86_64":
        emit = "llvm" if backend == "llvm" else "elf-asm" if target == "linux-x86_64" else "asm"
        p = run(compiler_tool(), checkout_arg(path), f"--target={target}", f"--emit={emit}",
                "--c-abi", "--safe")
    else:
        p = run(DRIVER, "emit-c-abi", path, f"--target={target}", f"--backend={backend}")
    assert p.returncode and not p.stdout and message in p.stderr, p


def accept_cabi(path, target, backend):
    if WINDOWS_CLI and target != "windows-x86_64":
        emit = "llvm" if backend == "llvm" else "elf-asm" if target == "linux-x86_64" else "asm"
        p = run(compiler_tool(), checkout_arg(path), f"--target={target}", f"--emit={emit}",
                "--c-abi", "--safe")
    else:
        p = run(DRIVER, "emit-c-abi", path, f"--target={target}", f"--backend={backend}")
    assert p.returncode == 0 and p.stdout and not p.stderr, (target, backend, p)


def host_target():
    system = platform.system()
    machine = platform.machine().lower()
    return {
        ("Linux", "x86_64"): "linux-x86_64",
        ("Darwin", "arm64"): "macos-aarch64",
        ("Darwin", "x86_64"): "macos-x86_64",
        ("Windows", "amd64"): "windows-x86_64",
        ("Windows", "x86_64"): "windows-x86_64",
    }.get((system, machine), "")


def emit_ir(source, target, opt, modules=()):
    names = [".build/test/zincar1"]
    if target == "macos-aarch64":
        names.append(".build/zincar1.aarch64")
    elif target == "macos-x86_64":
        names.append(".build/zincar1.macos")
    else:
        names.append(".build/zincar1")
    compiler = WINDOWS_COMPILER or next((ROOT / name for name in names if (ROOT / name).is_file()), None)
    assert compiler is not None, ("missing native compiler for IR emission", names)
    args = [str(compiler), checkout_arg(source) if WINDOWS_CLI else str(source), "--emit=ir", "--target=" + target, "--safe"]
    for module in modules:
        args.append("--module-source=" + module)
    args.append("--opt" if opt else "--no-opt")
    p = run(*args)
    assert p.returncode == 0 and not p.stderr, (args, p)
    return p.stdout


def f64(work):
    path = work / "case.zcr"
    exe = executable(work, "case")
    for backend in ("native", "llvm"):
        for opt in (["--no-opt"], ["--opt"]):
            args = [DRIVER, "build", "--safe", f"--backend={backend}", *opt, "-o", exe]
            p = run(*args, ROOT / "tests/fixtures/f64/typed.zcr")
            assert p.returncode == 0, p
            p = run(exe, "one", "two")
            assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p
            for bits in (4890909195324358656, 9218868437227405312, 9221120237041090882):
                path.write_text(f"fn main() i64{{let n:u64={bits};return i64_from_f64(f64_from_bits(n));}}")
                p = run(*args, path)
                assert p.returncode == 0, p
                p = run(exe)
                assert p.returncode == 1 and b"i64_from_f64 out of range" in p.stderr, p
    # Ordinary fixed arrays and views of f64/f32.
    for backend in ("native", "llvm"):
        for opt_index, opt in enumerate((["--no-opt"], ["--opt"])):
            built = executable(work, f"arrays-{backend}-{opt_index}")
            args = [DRIVER, "build", "--safe", f"--backend={backend}", *opt,
                    "-o", built, ROOT / "tests/fixtures/f64/arrays.zcr"]
            p = run(*args)
            assert p.returncode == 0, (args, p)
            p = run(built)
            assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), (args, p)
            oob = executable(work, f"array-oob-{backend}-{opt_index}")
            args = [DRIVER, "build", "--safe", f"--backend={backend}", *opt,
                    "-o", oob, ROOT / "tests/fixtures/f64/array_oob.zcr"]
            p = run(*args)
            assert p.returncode == 0, (args, p)
            p = run(oob)
            assert p.returncode == 1 and b"index out of bounds" in p.stderr, (args, p)
    # Ordinary f64 square root: one correctly rounded hardware instruction.
    for backend in ("native", "llvm"):
        for opt_index, opt in enumerate((["--no-opt"], ["--opt"])):
            root = executable(work, f"sqrt-{backend}-{opt_index}")
            args = [DRIVER, "build", "--safe", f"--backend={backend}", *opt,
                    "-o", root, ROOT / "tests/fixtures/f64/sqrt.zcr"]
            p = run(*args)
            assert p.returncode == 0, (args, p)
            p = run(root, "1")
            assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), (args, p)
    # Target-independent bit-pattern kernel through native and LLVM, plus
    # actual f64 runtime values through the same public API.
    for backend in ("native", "llvm"):
        for index, opt in enumerate((["--no-opt"], ["--opt"])):
            built = executable(work, f"format-group-{backend}-{index}")
            p = run(DRIVER, "build", "--safe", f"--backend={backend}", *opt,
                    "--module-source", "lib/f64_format.zcr",
                    "--module-source", "lib/bytes.zcr",
                    "--module-source", "tests/fixtures/f64/case_f64_format.zcr",
                    "--module-source", "tests/fixtures/f64/case_f64_format_runtime.zcr",
                    "-o", built, ROOT / "tests/fixtures/f64/format_group.zcr")
            assert p.returncode == 0, p
            for case in ("vectors", "runtime"):
                p = subprocess.run([built, case], cwd=work, env=WINDOWS_ENV, capture_output=True, timeout=120)
                assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), (backend, opt, case, p)


def f64_diagnostics(work):
    path = work / "case.zcr"
    for source in (
        "fn main() i64{let x:f64=1;return 0;}",
        "fn main() i64{let x:i64=f64_from_i64(1);return x;}",
        "fn main() i64{let x=f64_from_i64(1);if(x){return 1;}return 0;}",
        "fn main() i64{let x:f64=f64_from_i64(1)+2;return 0;}",
        "fn f(x:f64) f64{return x;} fn main() i64{f(1);return 0;}",
        "fn f(x:f64) f64{if(x==f64_from_i64(1)){return x;}} fn main() i64{return 0;}",
        "var g:f64=0; fn main() i64{return 0;}",
        "struct S{x:f64} fn main() i64{return 0;}",
    ):
        path.write_text(source)
        p = run(DRIVER, "check", path)
        assert p.returncode != 0 and not p.stdout and p.stderr, (source, p)
    for intrinsic in ("f64_from_bits", "f64_to_bits", "f64_from_i64", "i64_from_f64"):
        path.write_text(f"fn {intrinsic}(n:i64) i64{{return n;}} fn main() i64{{return 0;}}")
        p = run(DRIVER, "check", path)
        assert p.returncode != 0 and not p.stdout and b"is a built-in function" in p.stderr, p
    path.write_text("fn sqrt(x:f64) f64{return x;} fn main() i64{return 0;}")
    p = run(DRIVER, "check", path)
    assert p.returncode != 0 and not p.stdout and b"is a built-in function" in p.stderr, p
    # sqrt requires exactly one f64 argument.
    for source, want in (
        ("fn main() i64{let x:i64=1;return i64_from_f64(sqrt(x));}", b"sqrt requires an f64 argument"),
        ("fn main() i64{let f:f32=f32_from_i64(4);return i64_from_f64(sqrt(f));}", b"sqrt requires an f64 argument"),
        ("fn main() i64{return i64_from_f64(sqrt(f64_from_i64(4),f64_from_i64(2)));}", b"sqrt takes one f64 argument"),
    ):
        path.write_text(source)
        p = run(DRIVER, "check", path)
        assert p.returncode != 0 and not p.stdout and want in p.stderr, (source, p)
    path.write_text("fn f(x:i64) f64{switch(x){case 1{return f64_from_i64(1);}}} fn main() i64{return 0;}")
    p = run(DRIVER, "check", path)
    assert p.returncode != 0 and not p.stdout and b"f64 function may not fall through" in p.stderr, p
    path.write_text("fn main() i64{return i64_from_f64(f64_from_i64(40));}")
    for target in ("macos-x86_64", "windows-x86_64"):
        check_target(path, target)
    # Intel macOS and standalone Windows LLVM target gates both accept
    # ordinary f64. Cross-host checks verify LLVM IR emission without linking.
    ir = work / "f64-windows.ll"
    p = run(compiler_tool(), path, "--emit=llvm", "--target=windows-x86_64", "--safe")
    assert p.returncode == 0 and b"x86_64-pc-windows-msvc" in p.stdout, p
    path.write_text('export "C" fn value() i64 { return i64_from_f64(f64_from_i64(42)); }')
    for target in ("linux-x86_64", "macos-aarch64", "windows-x86_64"):
        for backend in ("native", "llvm"):
            accept_cabi(path, target, backend)


def f32(work):
    # Ordinary binary32: native and LLVM, default/--opt, checked and raw modes.
    for backend in ("native", "llvm"):
        for opt_index, opt in enumerate((["--no-opt"], ["--opt"])):
            for mode_index, mode in enumerate(([], ["--safe"], ["--raw"])):
                built = executable(work, f"f32-{backend}-{opt_index}-{mode_index}")
                args = [DRIVER, "build", *mode, f"--backend={backend}", *opt,
                        "-o", built, F32_TYPED]
                p = run(*args)
                assert p.returncode == 0, (args, p)
                p = run(built)
                assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), (args, p)


def f32_format(work):
    # Ordinary binary32 f-string formatting through the same public entry points.
    for backend in ("native", "llvm"):
        for opt_index, opt in enumerate((["--no-opt"], ["--opt"])):
            for mode_index, mode in enumerate(([], ["--safe"], ["--raw"])):
                built = executable(work, f"f32-fstring-{backend}-{opt_index}-{mode_index}")
                args = [DRIVER, "build", *mode, f"--backend={backend}", *opt,
                        "--module-source", "tests/fixtures/fstring_cases/case_fstring_f32.zcr",
                        "-o", built, F32_FSTRING]
                p = run(*args)
                assert p.returncode == 0, (args, p)
                p = subprocess.run([built], cwd=work, env=WINDOWS_ENV, capture_output=True, timeout=120)
                assert (p.returncode, p.stdout, p.stderr) == (42, F32_FSTRING_OUT, b""), (args, p)


def ir(work):
    # Compiler-emitted IR through the reference interpreter, default and --opt,
    # including exact cross-backend agreement for parse/math/transcend bits.
    target = host_target()
    if target in ("linux-x86_64", "macos-aarch64", "macos-x86_64", "windows-x86_64"):
        for opt in (False, True):
            ir = work / ("f32-ir-" + ("opt" if opt else "default") + ".ir")
            ir.write_bytes(emit_ir(F32_TYPED, target, opt))
            p = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "ir/interp.py"), str(ir)],
                               cwd=ROOT, capture_output=True, timeout=120)
            assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), (opt, p)
        for label, fixture, modules in (
            ("f64-parse", "tests/fixtures/f64/parse.zcr", ("lib/f64_parse.zcr", "tests/fixtures/numeric_cases/case_f64_parse.zcr")),
            ("f32-parse", "tests/fixtures/f32/parse.zcr", ("lib/f32_parse.zcr", "tests/fixtures/numeric_cases/case_f32_parse.zcr")),
            ("math-bits", "tests/fixtures/math.zcr", ("lib/math.zcr", "tests/fixtures/numeric_cases/case_math.zcr")),
            ("transcend-bits", "tests/fixtures/transcend_bits.zcr", ("lib/transcend.zcr",)),
        ):
            for opt in (False, True):
                ir = work / (label + ("-opt" if opt else "") + ".ir")
                ir.write_bytes(emit_ir(fixture, target, opt, modules))
                p = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "ir/interp.py"), str(ir)],
                                   cwd=ROOT, capture_output=True, timeout=120)
                assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), (label, opt, p)
        # Native and LLVM produce the same exact deterministic bits as the IR
        # fixture for the transcendental kernel.
        for backend in ("native", "llvm"):
            for opt_index, opt in enumerate((["--no-opt"], ["--opt"])):
                built = executable(work, f"transcend-bits-{backend}-{opt_index}")
                p = run(DRIVER, "build", "--safe", f"--backend={backend}", *opt,
                        "--module-source", "lib/transcend.zcr",
                        "-o", built, ROOT / "tests/fixtures/transcend_bits.zcr")
                assert p.returncode == 0, p
                p = subprocess.run([built], cwd=work, env=WINDOWS_ENV, capture_output=True, timeout=120)
                assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), (backend, opt, p)


def f32_traps(work):
    target = host_target()
    # i64_from_f32 traps are identical across native/LLVM (default, --opt) and IR.
    for trap in F32_TRAPS:
        for backend in ("native", "llvm"):
            for opt_index, opt in enumerate((["--no-opt"], ["--opt"])):
                built = executable(work, f"{trap.stem}-{backend}-{opt_index}")
                p = run(DRIVER, "build", "--safe", f"--backend={backend}", *opt,
                        "-o", built, trap)
                assert p.returncode == 0, (trap, backend, opt, p)
                p = run(built)
                assert p.returncode == 1 and b"i64_from_f32 out of range" in p.stderr, (trap, p)
        if target in ("linux-x86_64", "macos-aarch64", "macos-x86_64", "windows-x86_64"):
            ir = work / (trap.stem + ".ir")
            ir.write_bytes(emit_ir(trap, target, False))
            p = subprocess.run([sys.executable, "-I", "-B", str(ROOT / "ir/interp.py"), str(ir)],
                               cwd=ROOT, capture_output=True, timeout=120)
            assert p.returncode == 1 and b"i64_from_f32 out of range" in p.stderr, (trap, p)


def f32_diagnostics(work):
    path = work / "case.zcr"
    # Strict scalar conversion diagnostics and separator rules.
    for source, message in (
        ("fn main() i64{let x:f32=1;return 0;}", b"expected f32; use an explicit conversion"),
        ("fn main() i64{let x:i64=f32_from_i64(1);return x;}", b"f32 value needs a typed destination"),
        ("fn main() i64{let x=f32_from_i64(1);if(x){return 1;}return 0;}", b"f32 value needs a typed destination"),
        ("fn main() i64{let x:f32=f32_from_i64(1)+2;return 0;}", b"expected f32; use an explicit conversion"),
        ("fn f(x:f32) f32{return x;} fn main() i64{f(1);return 0;}", b"expected f32; use an explicit conversion"),
        ("fn f(x:f32) f64{return x;} fn main() i64{return 0;}", b"expected f64; use an explicit conversion"),
        ("fn main() i64{if (f32_from_i64(1) == f64_from_i64(1)) { return 1; } return 0;}",
         b"mixing f32 and f64 requires an explicit conversion"),
        ("fn main() i64{let x=f32_from_bits(1);return 0;}", b"wrong integer type for f32 conversion"),
        ("fn main() i64{let u:u32=1;let x=f32_from_i64(u);return 0;}", b"wrong integer type for f32 conversion"),
        ("fn main() i64{let x=f32_from_f64(f32_from_i64(1));return 0;}", b"wrong float type for f32 conversion"),
        ("fn main() i64{let x=f64_from_f32(f64_from_i64(1));return 0;}", b"wrong float type for f64 conversion"),
        ("fn f(x:f32) f32{if(x==f32_from_i64(1)){return x;}} fn main() i64{return 0;}",
         b"f32 function may not fall through"),
        ("fn f() f32 { return; } fn main() i64{return 0;}", b"missing f32 return value"),
        ("fn main() f32{return f32_from_i64(1);}", b"main cannot return f32"),
        ("fn main(x:f32) i64{return 0;}", b"main cannot take f32"),
        ("var g:f32=0; fn main() i64{return 0;}", b"f32 globals are not supported"),
        ("struct S{x:f32} fn main() i64{return 0;}", b"f32 fields are not supported"),
        ("var g:f64=0; fn main() i64{return 0;}", b"f64 globals are not supported"),
        ("struct S{x:f64} fn main() i64{return 0;}", b"f64 fields are not supported"),
        ("enum E { V(f32) } fn main() i64{return 0;}", b"f32 payloads are not supported"),
        ("fn main() i64{let p:*f32=0;return 0;}", b"C float pointers require emit-c-abi"),
        ("fn id<T>(x:T) T{return x;} fn main() i64{let x=id(f32_from_i64(1));return 0;}",
         b"requires a known scalar argument"),
        ("fn main() i64{var a=f32_from_i64(1);let b=f64_from_i64(2);a=b;return 0;}",
         b"expected f32; use an explicit conversion"),
        ("fn delay(x:i64) i64{return x;} fn f() f32 { defer delay(1); return f32_from_i64(1); } fn main() i64{return 0;}",
         b"defer with f32 return is not supported"),
    ):
        path.write_text(source)
        p = run(DRIVER, "check", path)
        assert p.returncode != 0 and not p.stdout and message in p.stderr, (source, p)
    for intrinsic in ("f32_from_bits", "f32_to_bits", "f32_from_i64", "i64_from_f32",
                      "f32_from_f64", "f64_from_f32"):
        path.write_text(f"fn {intrinsic}(n:i64) i64{{return n;}} fn main() i64{{return 0;}}")
        p = run(DRIVER, "check", path)
        assert p.returncode != 0 and not p.stdout and b"is a built-in function" in p.stderr, p
    f32_fstring = 'use std.io\nfn main() i64 { let x = f32_from_i64(1); return io::println(f"{x}"); }\n'
    path.write_text(f32_fstring)
    p = run(DRIVER, "check", path)
    assert (p.returncode, p.stdout, p.stderr) == (0, b"", b""), p
    for target in ("macos-x86_64", "windows-x86_64"):
        check_target(path, target)
    for source, message in (
        ('use std.io\nfn main() i64 { let x = f32_from_i64(1); let s = f"{x}"; return 0; }\n',
         b"f-string is not a value"),
        ('use std.io\nfn main() i64 { let x = f32_from_i64(1); return io::println(f"{x:d}"); }\n',
         b"format specifiers are not supported"),
        ('use std.io\nfn show(s: str) i64 { return 0; }\nfn main() i64 { let x = f32_from_i64(1); return show(f"{x}"); }\n',
         b"f-string is not a value"),
    ):
        path.write_text(source)
        p = run(DRIVER, "check", path)
        assert p.returncode != 0 and not p.stdout and message in p.stderr, (source, p)

    path.write_text("fn main() i64{return i64_from_f32(f32_from_i64(40));}")
    for target in ("macos-x86_64", "windows-x86_64"):
        check_target(path, target)
    p = run(compiler_tool(), path, "--emit=llvm", "--target=windows-x86_64", "--safe")
    assert p.returncode == 0 and b"x86_64-pc-windows-msvc" in p.stdout, p
    path.write_text('export "C" fn value() i64 { return i64_from_f32(f32_from_i64(42)); }')
    for target in ("linux-x86_64", "macos-aarch64", "windows-x86_64"):
        for backend in ("native", "llvm"):
            accept_cabi(path, target, backend)


GROUPS = {
    "f64": f64,
    "f64-diagnostics": f64_diagnostics,
    "f32": f32,
    "f32-format": f32_format,
    "ir": ir,
    "f32-traps": f32_traps,
    "f32-diagnostics": f32_diagnostics,
}


def run_groups(selected, workers=1):
    global _semantic_entry
    if selected and (len(set(selected)) != len(selected) or
                     any(name not in GROUPS for name in selected)):
        raise SystemExit("usage: f64_language.py [" + " | ".join(GROUPS) + "] ...")
    if (not WINDOWS_CLI and os.environ.get("ZINCAR_TEST_INSTALLED_SEMANTICS") == "1"
            and os.environ.get("ZINCAR_NO_NATIVE_DISPATCH") != "1"):
        semantic = runpy.run_path(str(ROOT / "tests/generic_functions.py"))
        # Validate and privately copy the release before any workers start.
        semantic["semantic_driver"]()
        _semantic_entry = semantic["semantic_test_argv"]
    def group(name):
        with tempfile.TemporaryDirectory(prefix="zincar-f64-language-", dir=ROOT if WINDOWS_CLI else None) as directory:
            GROUPS[name](Path(directory))
        print(f"FLOAT GROUP {name} PASS", flush=True)
    names = tuple(selected or GROUPS)
    if workers > 1:
        with ThreadPoolExecutor(max_workers=min(workers, len(names))) as pool:
            list(pool.map(group, names))
    else:
        for name in names:
            group(name)
    if not selected:
        print("Standalone f64/f32 type checks, runtime scalar loop and IEEE edge cases PASS")


if __name__ == "__main__":
    run_groups(sys.argv[1:])
