"""Exercise opaque local owners, including deterministic syscall injection."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import platform
import runpy
import os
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
POSITIVE = ROOT / "tests/fixtures/owned-bytes.zcr"
CLEANUP = ROOT / "tests/fixtures/owned-bytes-cleanup.zcr"


def run(argv, want=0):
    if _semantic_entry is not None:
        argv = _semantic_entry(argv)
    p = subprocess.run([str(x) for x in argv], cwd=ROOT, capture_output=True,
                       text=True, timeout=180)
    assert p.returncode == want, (argv, p.returncode, p.stdout, p.stderr)
    return p


def compile_ir(compiler, source):
    return run([compiler, source, "--emit=ir", "--safe",
                "--stdlib-root=" + str(ROOT / "lib")]).stdout


def check_rejections(work):
    cases = [
        ("let value = b;", "may only be named directly"),
        ("return b;", "may only be named directly"),
        ("let value = b[0];", "may only be named directly"),
        ("b = 0;", "may only be named directly"),
        ("bytes_reserve(b, bytes_len(b));", "mutably borrowed"),
        ("bytes_release(b); bytes_clear(b);", "after release"),
        ("bytes_release(b); bytes_release(b);", "after release"),
        ("if (1) { bytes_release(b); }", "direct safe function"),
        ("let x = bytes_release(b);", "must be a direct statement"),
        ("if (1) { let c = owned_bytes(); }", "direct safe function"),
        ("while (1) { bytes_release(b); }", "direct safe function"),
        ("while (1) { let c = owned_bytes(); }", "direct safe function"),
        ("if (1) { defer delay(1); }", "defer must be a direct statement"),
        ("let c = owned_bytes(-1);", "nonnegative integer literal"),
        ("let c = 1 + owned_bytes();", "let name = owned_bytes"),
        ("defer delay(b);", "may only be named directly"),
        ("delay(b);", "may only be named directly"),
    ]
    sources = [("fn delay(x:i64) i64 { return x; }\n"
                "fn main() i64 { let b = owned_bytes(); " + stmt
                + " return 0; }\n", want) for stmt, want in cases]
    sources.append(("fn make() f64 { let b = owned_bytes(); "
                    "return f64_from_i64(1); }\n"
                    "fn main() i64 { return i64_from_f64(make()); }\n",
                    "defer with f64 return is not supported"))
    borrow_cases = [
        ("fn f(x: mut owned_bytes) i64 { return 0; }",
         "f(b);", "requires a mutable borrow argument"),
        ("fn f(x: mut owned_bytes, y: mut owned_bytes) i64 { return 0; }",
         "f(mut b, mut b);", "mutably borrowed"),
        ("fn f(x: mut owned_bytes, n: i64) i64 { return n; }",
         "f(mut b, bytes_len(b));", "mutably borrowed"),
        ("fn f(x: mut owned_bytes) i64 { bytes_release(x); return 0; }",
         "f(mut b);", "borrowed byte buffer cannot be released"),
        ("fn f(x: mut owned_bytes) i64 { x = 0; return 0; }",
         "f(mut b);", "may only be named directly"),
        ("fn f(x: mut owned_bytes) i64 { let y = x; return 0; }",
         "f(mut b);", "may only be named directly"),
        ("fn f(x: mut owned_bytes) i64 { return x; }",
         "f(mut b);", "may only be named directly"),
        ("fn f(x: mut owned_bytes) i64 { return 0; }",
         "var n = 3; f(mut n);", "expected a named local owned byte buffer"),
        ("fn f(x: mut owned_bytes) i64 { return 0; }",
         "bytes_release(b); f(mut b);", "owned bytes cannot be used after release"),
        ("unsafe fn f(x: mut owned_bytes) i64 { return 0; }",
         "f(mut b);", "ordinary safe non-entry Zincar function"),
        ("fn f<T>(x: mut owned_bytes, n: T) T { return n; }",
         "f(mut b, 1);", "ordinary safe non-entry Zincar function"),
        ("unsafe fn f(x: i64) i64 { return 0; }",
         "f(mut b);", "ordinary safe Zincar function"),
        ("", "unknown(mut b);", "known ordinary Zincar function"),
    ]
    for helper, call, want in borrow_cases:
        sources.append((helper + "\nfn main() i64 { let b = owned_bytes(); " +
                        call + " return 0; }\n", want))
    sources.append(("fn main(x: mut owned_bytes) i64 { return 0; }\n",
                    "ordinary safe non-entry Zincar function"))
    def check_case(case):
        i, (source, want) = case
        src = work / f"reject-{i}.zcr"
        src.write_text(source, encoding="utf-8")
        for flags in ([], ["--safe", "--opt"]):
            p = run([CLI, "check", src, *flags], want=1)
            assert want in p.stderr, (source, p.stderr)

    # Positive native builds above prepare the shared toolchain. Each
    # rejection uses its own source path and still checks both flag modes.
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(check_case, enumerate(sources)))

    ffi = work / "reject-ffi.zcr"
    ffi.write_text('extern "C" fn f(x: mut owned_bytes) i64;\n', encoding="utf-8")
    p = run([CLI, "emit-c-abi", ffi], want=1)
    assert "ordinary safe non-entry Zincar function" in p.stderr, p.stderr

    module = work / "borrow-module.zcr"
    module.write_text("module bmod;\n"
                      "pub fn append(x: mut owned_bytes, src: readonly u8[]) i64 { "
                      "return bytes_append(x, src); }\n", encoding="utf-8")
    module_main = work / "borrow-module-main.zcr"
    module_main.write_text('use bmod\n'
                           "fn main() i64 { let b = owned_bytes(); "
                           "var src: [1]u8 = [42]; "
                           "if (bmod::append(mut b, src[0..1]) != 0) { return 1; } "
                           "return bytes_read(b, 0); }\n", encoding="utf-8")
    exe = work / "borrow-module"
    run([CLI, "build", module_main, "--module-source", str(module), "--safe", "--opt", "-o", exe])
    run([exe], want=42)


# An isolated test host overrides the interpreter syscall table. This makes
# resource accounting and OOM deterministic without a production test knob.
EVENT_HOST = r'''
import importlib
import sys
sys.path.insert(0, sys.argv[1])
interp_module = importlib.import_module("ir.interp")
model_module = importlib.import_module("ir.model")

def check_events(ir):
    interp = interp_module.Interp(model_module.parse(ir))
    alloc = interp.syscalls["mem_alloc"]
    free = interp.syscalls["mem_free"]
    events = []

    def tracked_alloc(n):
        if n == 19:
            events.append(("fail", 19))
            return -12
        p = alloc(n)
        assert p > 0, (n, p)
        events.append(("alloc", n))
        return p

    def tracked_free(p, n):
        code = free(p, n)
        assert code == 0, (p, n)
        events.append(("free", n))
        return code

    interp.syscalls.update(mem_alloc=tracked_alloc, mem_free=tracked_free,
                           getpid=lambda: (events.append(("defer", 0)) or 1))
    assert interp.call("main", []) == 0
    assert events == [
        ("alloc", 3), ("alloc", 5), ("defer", 0), ("free", 5), ("free", 3),
        ("alloc", 7), ("defer", 0), ("free", 7),
        ("alloc", 2), ("fail", 19), ("alloc", 9), ("free", 2), ("free", 9),
    ], events
    assert not interp.mappings, interp.mappings

check_events(sys.stdin.read())
'''

FSTRING_FAIL_HOST = r'''
import importlib
import sys
sys.path.insert(0, sys.argv[1])
interp_module = importlib.import_module("ir.interp")
model_module = importlib.import_module("ir.model")

interp = interp_module.Interp(model_module.parse(sys.stdin.read()))
alloc = interp.syscalls["mem_alloc"]
free = interp.syscalls["mem_free"]
events = []

def tracked_alloc(n):
    if n == 15:
        events.append(("fail", n))
        return -12
    events.append(("alloc", n))
    return alloc(n)

def tracked_free(p, n):
    code = free(p, n)
    assert code == 0, (p, n)
    events.append(("free", n))
    return code

interp.syscalls.update(mem_alloc=tracked_alloc, mem_free=tracked_free)
assert interp.call("main", []) == 42
assert events == [("alloc", 3), ("fail", 15), ("alloc", 3), ("fail", 15),
                  ("free", 3), ("free", 3)], events
assert not interp.mappings, interp.mappings
'''


def main():
    with tempfile.TemporaryDirectory(prefix="zincar-owned-bytes-") as tmp:
        work = Path(tmp)
        for flags in (["--safe"], ["--safe", "--opt"]):
            exe = work / "positive"
            run([CLI, "build", POSITIVE, *flags, "-o", exe])
            run([exe], want=42)
        native_cleanup = work / "cleanup-native.zcr"
        native_cleanup.write_text(CLEANUP.read_text(encoding="utf-8").replace(
            "try_grow(mut a, 19) != -12", "try_grow(mut a, 19) != 0"),
            encoding="utf-8")
        exe = work / "cleanup-native"
        run([CLI, "build", native_cleanup, "--safe", "--opt", "-o", exe])
        run([exe])
        if shutil.which("clang") and sys.platform != "win32":
            exe = work / "positive-llvm"
            run([CLI, "build", POSITIVE, "--safe", "--backend=llvm", "--opt", "-o", exe])
            run([exe], want=42)
        check_rejections(work)
        host = "aarch64" if sys.platform == "darwin" and platform.machine() == "arm64" else ""
        compiler = ROOT / (".build/zincar1." + host if host else ".build/zincar1")
        events = subprocess.run([sys.executable, "-I", "-B", "-c", EVENT_HOST, str(ROOT)],
                                cwd=ROOT, input=compile_ir(compiler, CLEANUP),
                                capture_output=True, text=True, timeout=180)
        assert events.returncode == 0, events.stderr
        fstr_fail = work / "fstring-fail.zcr"
        fstr_fail.write_text(
            'fn main() i64 {\n'
            '    let t = text();\n'
            '    if (text_append(t, "abc") != 0) { return 1; }\n'
            '    if (text_append(t, f"x={123} y=true") != -12) { return 2; }\n'
            '    if (text_len(t) != 3) { return 3; }\n'
            '    let b = owned_bytes();\n'
            '    let lit: readonly u8[] = "abc";\n'
            '    if (bytes_append(b, lit) != 0) { return 4; }\n'
            '    if (bytes_append(b, f"x={123} y=true") != -12) { return 5; }\n'
            '    if (bytes_len(b) != 3 || bytes_read(b, 0) != 97 || bytes_read(b, 2) != 99) { return 6; }\n'
            '    return 42;\n'
            '}\n', encoding="utf-8")
        failed = subprocess.run([sys.executable, "-I", "-B", "-c", FSTRING_FAIL_HOST, str(ROOT)],
                                cwd=ROOT, input=compile_ir(compiler, fstr_fail),
                                capture_output=True, text=True, timeout=180)
        assert failed.returncode == 0, failed.stderr
        no_owner = work / "plain.zcr"
        no_owner.write_text("fn main() i64 { return 0; }\n", encoding="utf-8")
        plain = compile_ir(compiler, no_owner)
        assert "mem_alloc" not in plain and "mem_free" not in plain
    print("OWNED BYTES PASS: native, exclusive use, early cleanup, deterministic allocation failure")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
