#!/usr/bin/env python3
"""Contract tests for the macOS arm64 native JIT: zincar run --jit FILE -- args.

Only the public CLI (and the standard frozen IR interpreter) is invoked; no project module is
imported. Linux/Windows JIT is not implemented in this stage; on another host this script reports
that and exits successfully so it can live beside the mac-specific CI step.
"""
import os
import pathlib
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"


def skip_if_not_apple_silicon():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        print("SKIP: native JIT tests run only on macOS arm64")
        sys.exit(0)


def run(argv, *, cwd=None, input_bytes=None, timeout=60, env=None):
    return subprocess.run(argv, cwd=cwd or ROOT, input=input_bytes,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, env=env)


def must(ok, message, detail=None):
    if not ok:
        if detail is not None:
            sys.stderr.write(str(detail) + "\n")
        raise AssertionError(message)


def compiler_path():
    candidates = [
        ROOT / ".build" / "zincar1.aarch64",
        ROOT / ".build" / "test" / "zincar1",
    ]
    for p in candidates:
        if p.is_file() and os.access(p, os.X_OK):
            return p
    raise AssertionError("no host compiler tool found; run the test suite first")


def run_native(script, *args, flags=(), **kw):
    return run([str(CLI), "run", *flags, str(script), "--", *args], **kw)


def run_jit(script, *args, flags=(), **kw):
    return run([str(CLI), "run", "--jit", *flags, str(script), "--", *args], **kw)


def ir_interp(script, work):
    c1 = compiler_path()
    ir = run([str(c1), str(script), "--target=macos-aarch64", "--emit=ir",
              "--source-cwd=" + str(ROOT), "--stdlib-root=" + str(ROOT / "lib")])
    must(ir.returncode == 0, "frontend IR emission failed", ir.stderr)
    ir_path = work / "program.ir"
    ir_path.write_bytes(ir.stdout)
    return run([sys.executable, str(ROOT / "ir" / "interp.py"), str(ir_path)], cwd=ROOT)


def test_empty(work):
    src = work / "empty.zcr"
    src.write_text("fn main() { return 0; }\n")
    r = run_jit(src)
    must(r.returncode == 0 and r.stdout == b"" and r.stderr == b"", "empty JIT failed", r)
    n = run_native(src)
    must(n.returncode == 0 and n.stdout == b"" and n.stderr == b"", "empty native failed", n)


def test_functions_branches_strings(work):
    src = work / "complex.zcr"
    src.write_text(
        "fn gcd(a0, b0) {\n"
        "    var a = a0;\n"
        "    var b = b0;\n"
        "    while (b != 0) {\n"
        "        let t = b;\n"
        "        b = a % b;\n"
        "        a = t;\n"
        "    }\n"
        "    return a;\n"
        "}\n"
        "fn fib(n) {\n"
        "    if (n < 2) { return n; }\n"
        "    return fib(n - 1) + fib(n - 2);\n"
        "}\n"
        "fn main() {\n"
        "    let g = gcd(84, 36);\n"
        "    let f = fib(10);\n"
        "    if (g == 12 && f == 55) {\n"
        "        sys_write(1, \"branch ok\\n\", 10);\n"
        "        return 42;\n"
        "    }\n"
        "    sys_write(1, \"branch bad\\n\", 11);\n"
        "    return 1;\n"
        "}\n")
    want_out = b"branch ok\n"
    jit = run_jit(src)
    must(jit.returncode == 42 and jit.stdout == want_out and jit.stderr == b"",
         "JIT complex program mismatch", jit)
    jit_opt = run_jit(src, flags=("--opt",))
    must(jit_opt.returncode == 42 and jit_opt.stdout == want_out and jit_opt.stderr == b"",
         "JIT --opt complex program mismatch", jit_opt)
    native = run_native(src)
    must(native.returncode == jit.returncode and native.stdout == jit.stdout,
         "JIT/native complex mismatch", native)
    ir = ir_interp(src, work)
    must(ir.returncode == jit.returncode and ir.stdout == jit.stdout,
         "JIT/IR interpreter complex mismatch", ir)


def test_safe_option(work):
    src = work / "safe.zcr"
    src.write_text('import "std:io";\nfn main() i64 {\n'
                   '    return io::write_line(io::STDOUT, "safe");\n}\n')
    jit = run_jit(src, flags=("--safe",))
    native = run_native(src, flags=("--safe",))
    must(jit.returncode == 0 and jit.stdout == b"safe\n" and jit.stderr == b"",
         "JIT --safe failed", jit)
    must(native.returncode == jit.returncode and native.stdout == jit.stdout,
         "JIT --safe/native mismatch", native)


def test_arguments(work):
    src = work / "args.zcr"
    src.write_text(
        'import "std:io";\nimport "std:args";\n'
        "fn main() i64 {\n"
        "    let n = args::count();\n"
        "    var i = 1;\n"
        "    while (i < n) {\n"
        "        let rc = io::write_line(io::STDOUT, args::get(i));\n"
        "        if (rc != 0) { return 2; }\n"
        "        i = i + 1;\n"
        "    }\n"
        "    return 7;\n"
        "}\n")
    argv = ["with space", "", "--flag", 'quote"x', "unicodé", "-"]
    jit = run_jit(src, *argv)
    expected = b"with space\n\n--flag\nquote\"x\nunicod\xc3\xa9\n-\n"
    must(jit.returncode == 7 and jit.stdout == expected and jit.stderr == b"",
         "JIT argument forwarding mismatch", jit)
    native = run_native(src, *argv)
    must(native.returncode == jit.returncode and native.stdout == jit.stdout,
         "JIT/native argument mismatch", native)


def test_stdin_filter(work):
    src = work / "filter.zcr"
    src.write_text(
        "fn main() i64 {\n"
        "    var buf: [4096]u8 = [];\n"
        "    while (1) {\n"
        "        var n = 0;\n"
        "        unsafe { n = sys_read(0, ptr(buf), 4096); }\n"
        "        if (n <= 0) { break; }\n"
        "        var off = 0;\n"
        "        while (off < n) {\n"
        "            var w = 0;\n"
        "            unsafe { w = sys_write(1, ptr(buf) + off, n - off); }\n"
        "            if (w <= 0) { return 1; }\n"
        "            off = off + w;\n"
        "        }\n"
        "    }\n"
        "    return 0;\n"
        "}\n")
    for data in (b"", b"hello filter\nline2", bytes(range(256)) * 20):
        jit = run_jit(src, input_bytes=data)
        must(jit.returncode == 0 and jit.stdout == data and jit.stderr == b"",
             "JIT filter mismatch", jit)
        native = run_native(src, input_bytes=data)
        must(native.returncode == jit.returncode and native.stdout == jit.stdout,
             "JIT/native filter mismatch", native)


def test_crash_isolation(work):
    src = work / "crash.zcr"
    src.write_text("fn main() {\n    var p = 0;\n    unsafe { return get64(p); }\n}\n")
    r = run_jit(src)
    must(r.returncode == 139, "script crash should map to 128+SIGSEGV", r)
    must(b"terminated by signal 11" in r.stderr, "missing crash diagnostic", r)
    must(b"Traceback" not in r.stderr, "CLI exposed a Python traceback", r)
    # The CLI itself is still usable after the child crashed.
    again = run_jit(work / "empty.zcr")
    must(again.returncode == 0, "CLI unusable after script crash", again)


def test_ctrl_c(work):
    src = work / "block.zcr"
    src.write_text(
        "fn main() i64 {\n"
        "    var buf: [64]u8 = [];\n"
        "    while (1) {\n"
        "        var n = 0;\n"
        "        unsafe { n = sys_read(0, ptr(buf), 64); }\n"
        "        if (n <= 0) { break; }\n"
        "        var w = 0;\n"
        "        unsafe { w = sys_write(1, ptr(buf), n); }\n"
        "        if (w <= 0) { return 1; }\n"
        "    }\n"
        "    return 0;\n"
        "}\n")
    p = subprocess.Popen([str(CLI), "run", "--jit", str(src)],
                         cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, start_new_session=True)
    try:
        p.stdin.write(b"x")
        p.stdin.flush()
        first = p.stdout.read(1)
        must(first == b"x", "filter did not produce first byte before Ctrl-C")
        os.killpg(p.pid, signal.SIGINT)
        try:
            out, err = p.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
            raise AssertionError("JIT process did not stop after SIGINT")
        must(p.returncode == 130, "Ctrl-C should exit 130", (p.returncode, out, err))
        must(b"Traceback" not in err, "Ctrl-C exposed a Python traceback", err)
    finally:
        if p.poll() is None:
            p.kill()
            p.wait()


def test_errors(work):
    src = work / "empty.zcr"
    cases = [
        (["run", "--jit", "--target=linux-x86_64", str(src)],
         2, b"only implemented on macOS arm64"),
        (["run", "--jit", "--stack-guard", str(src)],
         2, b"does not support --stack-guard"),
        (["run", "--jit", "--backend=llvm", str(src)],
         2, b"requires the native backend"),
        (["build", "--jit", str(src)],
         2, b"requires the run command"),
    ]
    for argv, code, text in cases:
        r = run([str(CLI), *argv])
        must(r.returncode == code and text in r.stderr,
             "unsupported JIT option did not fail clearly", (argv, r))
    bad = work / "bad.zcr"
    bad.write_text("fn main() { broken( }\n")
    r = run_jit(bad)
    must(r.returncode == 1 and b"bad.zcr" in r.stderr and b"Traceback" not in r.stderr,
         "JIT compile error handling mismatch", r)


def snapshot_tree(root):
    out = []
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames.sort()
        for name in sorted(filenames):
            p = pathlib.Path(dirpath) / name
            try:
                st = p.stat()
            except OSError:
                continue
            out.append((str(p.relative_to(root)), st.st_size, st.st_mtime_ns))
    return out


def test_no_intermediate_artifacts(work):
    src = work / "filter.zcr"
    src.write_text(
        "fn main() i64 {\n"
        "    var buf: [64]u8 = [];\n"
        "    var n = 0;\n"
        "    unsafe { n = sys_read(0, ptr(buf), 64); }\n"
        "    if (n <= 0) { return 0; }\n"
        "    unsafe { sys_write(1, ptr(buf), n); }\n"
        "    return 3;\n"
        "}\n")
    before_build = snapshot_tree(ROOT / ".build")
    before_work = snapshot_tree(work)
    r = run_jit(src, input_bytes=b"artifact-check")
    must(r.returncode == 3 and r.stdout == b"artifact-check" and r.stderr == b"",
         "artifact probe JIT run failed", r)
    must(snapshot_tree(ROOT / ".build") == before_build,
         "JIT run changed files under .build")
    must(snapshot_tree(work) == before_work,
         "JIT run created or changed files in the working tree")
    if shutil.which("sandbox-exec"):
        deny = "(version 1)(allow default)(deny file-write*)"
        wrapped = run(["sandbox-exec", "-p", deny, str(CLI), "run", "--jit", str(src)],
                      input_bytes=b"sandboxed")
        must(wrapped.returncode == 3 and wrapped.stdout == b"sandboxed" and wrapped.stderr == b"",
             "JIT chain performed a forbidden file write under sandbox-exec", wrapped)


def main():
    skip_if_not_apple_silicon()
    with tempfile.TemporaryDirectory(prefix="zincar-jit-test-") as d:
        work = pathlib.Path(d)
        test_empty(work)
        print("  ok empty script")
        test_functions_branches_strings(work)
        print("  ok functions / branches / static strings / IR parity")
        test_safe_option(work)
        print("  ok --safe")
        test_arguments(work)
        print("  ok argument forwarding")
        test_stdin_filter(work)
        print("  ok stdin -> stdout filter")
        test_crash_isolation(work)
        print("  ok crash isolation")
        test_ctrl_c(work)
        print("  ok Ctrl-C exit 130")
        test_errors(work)
        print("  ok unsupported/malformed clear errors")
        test_no_intermediate_artifacts(work)
        print("  ok no intermediate files / no file writes")
    print("JIT PASS")


if __name__ == "__main__":
    main()
