#!/usr/bin/env python3
"""Contract tests for the macOS arm64 native JIT: zincar run --jit FILE -- args.

Runtime cases use the public CLI and standard frozen IR interpreter. Bridge source publication
is also exercised with a synchronized group of cache writers. Linux/Windows JIT is not implemented in this stage; on another host this script reports
that and exits successfully so it can live beside the mac-specific CI step.
"""
from concurrent.futures import ThreadPoolExecutor
import os
import pathlib
import platform
import runpy
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
from unittest.mock import patch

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
        (["run", "--no-write", str(src)],
         2, b"requires --jit"),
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
    # Preparation is a separate step; only the prepared execution path is claimed zero-write.
    prepared = run([str(CLI), "prepare-jit"])
    must(prepared.returncode == 0 and b"JIT tools ready" in prepared.stdout,
         "prepare-jit failed", prepared)
    before_build = snapshot_tree(ROOT / ".build")
    before_work = snapshot_tree(work)
    r = run_jit(src, flags=("--no-write",), input_bytes=b"artifact-check")
    must(r.returncode == 3 and r.stdout == b"artifact-check" and r.stderr == b"",
         "artifact probe strict JIT run failed", r)
    must(snapshot_tree(ROOT / ".build") == before_build,
         "--jit --no-write changed files under .build")
    must(snapshot_tree(work) == before_work,
         "--jit --no-write created or changed files in the working tree")
    if shutil.which("sandbox-exec"):
        deny = "(version 1)(allow default)(deny file-write*)"
        wrapped = run(["sandbox-exec", "-p", deny, str(CLI), "run", "--jit", "--no-write", str(src)],
                      input_bytes=b"sandboxed")
        must(wrapped.returncode == 3 and wrapped.stdout == b"sandboxed" and wrapped.stderr == b"",
             "prepared strict JIT chain performed a forbidden file write under sandbox-exec", wrapped)


STAGE_DIRS = ("bin", "bootstrap", "compiler", "seed", "cc", "asm0", "rt", "lib",
              "tools", "limits", "ir", "examples")
STAGE_FILES = ("zincarc", "bootstrap.lock")


def stage_checkout(dest):
    dest.mkdir(parents=True, exist_ok=False)
    for name in STAGE_DIRS:
        shutil.copytree(ROOT / name, dest / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in STAGE_FILES:
        shutil.copy2(ROOT / name, dest / name)
    (dest / "probe.zcr").write_text(
        'fn main() { sys_write(1, "cold ok\\n", 8); return 42; }\n')
    return dest


def temp_leftovers(build_dir):
    if not build_dir.exists():
        return []
    bad = []
    for dirpath, dirnames, filenames in os.walk(build_dir):
        for name in dirnames + filenames:
            if (".new" in name or ".tmp" in name or name.startswith("jitc-")
                    or name.startswith("jit-runner-")):
                bad.append(str(pathlib.Path(dirpath, name).relative_to(build_dir)))
    return sorted(bad)


def test_empty_cache_contract_and_failure(work):
    copy = stage_checkout(work / "stage-empty")
    cli = copy / "bin" / "zincar"
    # 1. Strict mode with an empty tool cache refuses without writing anything.
    before = snapshot_tree(copy)
    strict_missing = subprocess.run([str(cli), "run", "--jit", "--no-write", "probe.zcr"],
                                    cwd=copy, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    timeout=60)
    must(strict_missing.returncode == 2, "strict no-write must refuse missing JIT tools", strict_missing)
    must(b"requires prepared JIT tools" in strict_missing.stderr and
         b"zincar prepare-jit" in strict_missing.stderr,
         "strict missing-tools error must explain how to prepare", strict_missing)
    must(not (copy / ".build").exists(), "strict no-write created .build cache")
    must(snapshot_tree(copy) == before, "strict no-write changed the source checkout")

    # 2. A normal first invocation on an empty checkout builds the cache and runs; this is
    # explicitly not a zero-write path.
    first = subprocess.run([str(cli), "run", "--jit", "probe.zcr"],
                           cwd=copy, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=180)
    must(first.returncode == 42 and first.stdout == b"cold ok\n" and first.stderr == b"",
         "empty-cache first normal JIT run failed", first)
    jitc = copy / ".build" / "jitc.macos-aarch64"
    runner = copy / ".build" / "jit_runner.macos-aarch64"
    must(jitc.is_file() and runner.is_file(), "empty-cache first run did not publish JIT tools")
    must(os.access(jitc, os.X_OK) and os.access(runner, os.X_OK),
         "published JIT tools are not executable")
    must(temp_leftovers(copy / ".build") == [],
         "empty-cache first run left temporary files", temp_leftovers(copy / ".build"))

    # 3. Once prepared, strict mode runs under a sandbox that forbids all filesystem writes.
    if shutil.which("sandbox-exec"):
        deny = "(version 1)(allow default)(deny file-write*)"
        rc = subprocess.run(["sandbox-exec", "-p", deny, str(cli), "run", "--jit", "--no-write", "probe.zcr"],
                            cwd=copy, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        must(rc.returncode == 42 and rc.stdout == b"cold ok\n" and rc.stderr == b"",
             "prepared empty-cache strict run under sandbox failed", rc)

    # 4. A failed rebuild must preserve an existing usable runner and leave no temp residue.
    original_bytes = runner.read_bytes()
    original_stat = runner.stat()
    os.utime(runner, (0, 0))
    fakebin = work / "fakebin"
    fakebin.mkdir()
    fake = fakebin / "clang"
    fake.write_text("#!/bin/sh\nexit 1\n")
    fake.chmod(0o755)
    env = os.environ.copy()
    env["PATH"] = str(fakebin) + os.pathsep + env.get("PATH", "")
    failed = subprocess.run([str(cli), "prepare-jit"], cwd=copy, env=env,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    must(failed.returncode != 0, "failing JIT runner build unexpectedly succeeded", failed)
    must(runner.read_bytes() == original_bytes, "failed rebuild damaged existing JIT runner")
    must(temp_leftovers(copy / ".build") == [],
         "failed rebuild left temporary files", temp_leftovers(copy / ".build"))
    os.utime(runner, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    # Also verify a failure with no previous runner leaves no final product and no temp file.
    runner.unlink()
    failed2 = subprocess.run([str(cli), "prepare-jit"], cwd=copy, env=env,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
    must(failed2.returncode != 0 and not runner.exists(),
         "failed first build published a partial runner", failed2)
    must(temp_leftovers(copy / ".build") == [],
         "failed first build left temporary files", temp_leftovers(copy / ".build"))
    runner.write_bytes(original_bytes)
    runner.chmod(0o755)
    os.utime(runner, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
    ready = subprocess.run([str(cli), "prepare-jit"], cwd=copy,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    must(ready.returncode == 0 and runner.read_bytes() == original_bytes,
         "restored JIT runner was not accepted as ready", ready)


def test_concurrent_bridge_publication(work):
    bridge = runpy.run_path(str(ROOT / "asm0" / "arm64_bridge.py"))
    src = ROOT / "bootstrap" / "2026.12.14-02e0ba1" / "src" / "zincar" / "as.zcr"
    cache = work / "bridge-cache"
    entry = bridge["prepare"](src, cache)
    include = entry.with_name("as_arm64.zcr")
    expected = {entry: entry.read_bytes(), include: include.read_bytes()}
    staged = threading.Barrier(5)
    release = threading.Barrier(5)
    replace = os.replace

    def publish(tmp, dest):
        tmp = pathlib.Path(tmp)
        dest = pathlib.Path(dest)
        must(tmp != dest and tmp.parent == dest.parent,
             "bridge temp must be unique and on the same filesystem", (tmp, dest))
        must(tmp.read_bytes() == expected[dest], "bridge staged incomplete source", tmp)
        if dest == include:
            staged.wait(timeout=20)
            release.wait(timeout=20)
        return replace(tmp, dest)

    with patch.object(os, "replace", side_effect=publish):
        with ThreadPoolExecutor(max_workers=4) as pool:
            writers = [pool.submit(bridge["prepare"], src, cache) for _ in range(4)]
            # Pause all four writers just before publication; the currently
            # published entry and include must still be complete and readable.
            staged.wait(timeout=20)
            before = {p: p.read_bytes() for p in expected}
            release.wait(timeout=20)
            must(before == expected, "bridge writer invalidated a live source file")
            for writer in writers:
                must(writer.result(timeout=20) == entry, "bridge writer chose another path")
    must({p: p.read_bytes() for p in expected} == expected,
         "bridge published incomplete source")
    must(set(entry.parent.iterdir()) == set(expected), "bridge left temporary source files")


def test_concurrent_empty_cache_first_start(work):
    copy = stage_checkout(work / "stage-concurrent")
    cli = copy / "bin" / "zincar"
    procs = []
    for _ in range(4):
        procs.append(subprocess.Popen([str(cli), "run", "--jit", "probe.zcr"],
                                      cwd=copy, stdout=subprocess.PIPE, stderr=subprocess.PIPE))
    results = []
    for p in procs:
        out, err = p.communicate(timeout=240)
        results.append((p.returncode, out, err))
    for result in results:
        must(result[0] == 42 and result[1] == b"cold ok\n" and result[2] == b"",
             "concurrent empty-cache first start failed", result)
    jitc = copy / ".build" / "jitc.macos-aarch64"
    runner = copy / ".build" / "jit_runner.macos-aarch64"
    must(jitc.is_file() and runner.is_file() and os.access(runner, os.X_OK),
         "concurrent build did not publish complete JIT tools")
    must(runner.stat().st_size > 0 and jitc.stat().st_size > 0,
         "concurrent build published empty JIT tools")
    finals = sorted(p.name for p in (copy / ".build").glob("*jit*"))
    must(finals == ["jit_runner.macos-aarch64", "jitc.macos-aarch64"],
         "concurrent build left extra JIT files", finals)
    must(temp_leftovers(copy / ".build") == [],
         "concurrent build left temporary files", temp_leftovers(copy / ".build"))
    again = subprocess.run([str(cli), "run", "--jit", "--no-write", "probe.zcr"],
                           cwd=copy, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    must(again.returncode == 42 and again.stdout == b"cold ok\n" and again.stderr == b"",
         "concurrently published JIT tools are not usable", again)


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
        print("  ok prepared --no-write: no file writes under sandbox")
        test_empty_cache_contract_and_failure(work)
        print("  ok empty cache: strict refusal / first build / failure preservation")
        test_concurrent_bridge_publication(work)
        print("  ok concurrent bridge publication preserves complete source")
        test_concurrent_empty_cache_first_start(work)
        print("  ok concurrent empty-cache first start (4 processes)")
    print("JIT PASS")


if __name__ == "__main__":
    main()
