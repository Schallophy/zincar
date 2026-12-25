#!/usr/bin/env python3
"""Installed single-file JIT contract tests (macOS arm64).

The test stages a fresh source checkout, runs the real source installer
(tools/bootstrap.py --install), then exercises the installed launcher. It never calls a JIT
preparation command or warms a .build cache before the acceptance run.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
import pathlib
import platform
import runpy
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import threading
from unittest.mock import patch

ROOT = pathlib.Path(__file__).resolve().parents[1]

STAGE_DIRS = ("bin", "bootstrap", "compiler", "seed", "cc", "asm0", "rt", "lib",
              "tools", "limits", "ir", "examples")
STAGE_FILES = ("zincarc", "bootstrap.lock")


def skip_if_not_apple_silicon():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        print("SKIP: installed single-file JIT tests run only on macOS arm64")
        sys.exit(0)


def run(argv, *, cwd=None, input_bytes=None, timeout=60, env=None):
    return subprocess.run(argv, cwd=cwd, input=input_bytes,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          timeout=timeout, env=env)


def must(ok, message, detail=None):
    if not ok:
        if detail is not None:
            sys.stderr.write(str(detail) + "\n")
        raise AssertionError(message)


def snapshot_tree(root):
    out = []
    root = pathlib.Path(root)
    if not root.exists():
        return out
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


def stage_checkout(dest):
    dest.mkdir(parents=True, exist_ok=False)
    historical = (ROOT / "bootstrap.lock").exists()
    for name in STAGE_DIRS:
        if not historical and name in ("seed", "cc", "asm0"):
            continue
        if not historical and name == "bootstrap":
            shutil.copytree(ROOT / "bootstrap/native", dest / "bootstrap/native")
        else:
            shutil.copytree(ROOT / name, dest / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
    if historical:
        for name in STAGE_FILES:
            shutil.copy2(ROOT / name, dest / name)
    (dest / "tests").mkdir()
    shutil.copytree(ROOT / "tests/lib", dest / "tests/lib",
                    ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / "tests/bootstrap.zcr", dest / "tests/bootstrap.zcr")
    return dest


def install_checkout(copy_root):
    r = run([sys.executable, "-I", "-B", "tools/bootstrap.py", "--install"],
            cwd=copy_root, timeout=240)
    must(r.returncode == 0, "source installation failed", r)
    for name in ("jitc.macos-aarch64", "jit_runner.macos-aarch64", "jit-tools.json",
                 "zincar-native", "native-driver.json"):
        p = copy_root / ".build" / name
        must(p.is_file(), "installer did not install .build/" + name, r)
    must(os.access(copy_root / ".build/jit_runner.macos-aarch64", os.X_OK),
         "installed JIT runner is not executable")
    must(os.access(copy_root / ".build/zincar-native", os.X_OK),
         "installed native driver is not executable")
    return copy_root


def make_readonly(root):
    saved = {}
    root = pathlib.Path(root)
    for p in [root] + sorted(root.rglob("*")):
        st = p.stat()
        saved[str(p)] = stat.S_IMODE(st.st_mode)
        os.chmod(p, stat.S_IMODE(st.st_mode) & ~(stat.S_IWUSR | stat.S_IWGRP | stat.S_IWOTH))
    return saved


def restore_modes(saved):
    for p, mode in saved.items():
        try:
            os.chmod(p, mode)
        except OSError:
            pass


def write_script(path, text):
    path.write_text(text)
    return path


JIT_CONTRACT = runpy.run_path(str(ROOT / "tests/jit_contract.py"))
ARGS_SCRIPT = JIT_CONTRACT["ARGS_SCRIPT"]


WRITE_SCRIPT = """use std.args
fn main() i64 {
    if (args::count() < 2) { return 2; }
    let p = args::get(1);
    var fd = 0;
    unsafe { fd = sys_create(p, 420); }
    if (fd < 0) { return 3; }
    var w = 0;
    unsafe { w = sys_write(fd, "hello file\\n", 11); }
    unsafe { sys_close(fd); }
    if (w != 11) { return 4; }
    return 7;
}
"""

def run_default(cli, script, *args, flags=(), **kw):
    return run([str(cli), "run", *flags, str(script), "--", *args], **kw)


def run_native_option(cli, script, *args, flags=(), **kw):
    return run([str(cli), "run", "--native", *flags, str(script), "--", *args], **kw)


def test_real_install_acceptance(work, installed):
    cli = installed / "bin/zincar"
    ro_cwd = work / "readonly working"
    ro_cwd.mkdir()
    probe = write_script(ro_cwd / "probe.zcr", ARGS_SCRIPT)
    write_src = write_script(work / "write.zcr", WRITE_SCRIPT)
    out_dir = work / "user output"
    out_dir.mkdir()
    out_file = out_dir / "written.txt"

    front = work / "external bin"
    front.mkdir()
    (front / "zincar").symlink_to(cli)
    path_env = {**os.environ, "PATH": str(front) + os.pathsep + os.environ.get("PATH", "")}

    before_build = snapshot_tree(installed / ".build")
    before_cwd = snapshot_tree(ro_cwd)
    saved_cwd = make_readonly(ro_cwd)
    saved_build = make_readonly(installed / ".build")
    try:
        args = ["with space", "", "--flag", 'quote"x', "unicodé", "-"]
        expected = b"with space\n\n--flag\nquote\"x\nunicod\xc3\xa9\n-\n"
        cmd = [str(cli), "run", "./probe.zcr", "--", *args]
        direct = run(cmd, cwd=ro_cwd, timeout=30)
        must(direct.returncode == 42 and direct.stdout == expected and direct.stderr == b"",
             "installed default run failed from read-only cwd/cache", direct)
        linked = run(["zincar", *cmd[1:]], cwd=ro_cwd, timeout=30, env=path_env)
        must(linked.returncode == 42 and linked.stdout == expected and linked.stderr == b"",
             "installed default run failed through a PATH symlink", linked)
        if shutil.which("sandbox-exec"):
            deny = "(version 1)(allow default)(deny file-write*)"
            sandboxed = run(["sandbox-exec", "-p", deny, *cmd], cwd=ro_cwd, timeout=30)
            must(sandboxed.returncode == 42 and sandboxed.stdout == expected and sandboxed.stderr == b"",
                 "installed default run failed under write-denying sandbox", sandboxed)
        must(snapshot_tree(installed / ".build") == before_build,
             "default run changed the installed cache/checkouts")
        must(snapshot_tree(ro_cwd) == before_cwd,
             "default run wrote in the working directory")
        # A script may still create/write a user-specified file in a normal environment.
        wrote = run([str(cli), "run", str(write_src), "--", str(out_file)], cwd=ro_cwd, timeout=30)
        must(wrote.returncode == 7 and wrote.stdout == b"" and wrote.stderr == b"",
             "script writing a user file failed", wrote)
        must(out_file.read_bytes() == b"hello file\n",
             "script user-file content mismatch")
        must(snapshot_tree(installed / ".build") == before_build,
             "script file write changed the installed tool cache")
        must(snapshot_tree(ro_cwd) == before_cwd,
             "script user-file write changed the read-only cwd")
    finally:
        restore_modes(saved_build)
        restore_modes(saved_cwd)


def test_uninstalled_and_tool_failures(work, installed):
    # A fresh checkout without installation must refuse without creating .build or changing files.
    fresh = stage_checkout(work / "fresh-no-install")
    probe = write_script(fresh / "probe.zcr", "fn main() { return 0; }\n")
    before = snapshot_tree(fresh)
    cli = fresh / "bin/zincar"
    r = run([str(cli), "run", str(probe)], cwd=fresh, timeout=30)
    must(r.returncode == 1 and b"installed JIT tools are missing" in r.stderr and
         b"python3 tools/bootstrap.py --install" in r.stderr,
         "uninstalled default run did not fail clearly", r)
    must(not (fresh / ".build").exists(), "uninstalled default run created .build")
    must(snapshot_tree(fresh) == before, "uninstalled default run modified the checkout")
    if shutil.which("sandbox-exec"):
        deny = "(version 1)(allow default)(deny file-write*)"
        sr = run(["sandbox-exec", "-p", deny, str(cli), "run", str(probe)], cwd=fresh, timeout=30)
        must(sr.returncode == 1 and b"installed JIT tools are missing" in sr.stderr,
             "uninstalled refusal under sandbox was not clean", sr)
        must(not (fresh / ".build").exists(), "sandboxed uninstalled run created .build")

    cli = installed / "bin/zincar"
    p = write_script(work / "probe2.zcr", "fn main() { return 0; }\n")
    build = installed / ".build"
    runner = build / "jit_runner.macos-aarch64"
    jitc = build / "jitc.macos-aarch64"
    manifest = build / "jit-tools.json"
    saved_manifest = manifest.read_bytes()
    saved_jitc = jitc.read_bytes()
    source_env = {**os.environ, "ZINCAR_NO_NATIVE_DISPATCH": "1"}

    backup = work / "runner.saved"
    shutil.move(runner, backup)
    before = snapshot_tree(build)
    try:
        r = run([str(cli), "run", str(p)], cwd=work, timeout=30, env=source_env)
        must(r.returncode == 1 and b"installed JIT tools are missing" in r.stderr and
             b"jit_runner.macos-aarch64" in r.stderr and b"bootstrap.py --install" in r.stderr,
             "missing installed runner did not fail clearly", r)
        must(not runner.exists(), "missing runner was secretly rebuilt")
        must(snapshot_tree(build) == before, "missing runner failure wrote files")
    finally:
        shutil.move(backup, runner)

    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
        data["version"] = "0" * 64
        manifest.write_text(json.dumps(data), encoding="utf-8")
        before = snapshot_tree(build)
        r = run([str(cli), "run", str(p)], cwd=work, timeout=30, env=source_env)
        must(r.returncode == 1 and b"version mismatch" in r.stderr and
             b"bootstrap.py --install" in r.stderr,
             "manifest version mismatch did not fail clearly", r)
        must(snapshot_tree(build) == before, "version mismatch failure wrote files")
    finally:
        manifest.write_bytes(saved_manifest)

    try:
        corrupted = bytearray(saved_jitc)
        corrupted[-1] ^= 0x55
        jitc.write_bytes(bytes(corrupted))
        before = snapshot_tree(build)
        r = run([str(cli), "run", str(p)], cwd=work, timeout=30, env=source_env)
        must(r.returncode == 1 and b"version mismatch" in r.stderr and
             b"jitc.macos-aarch64" in r.stderr,
             "corrupted installed JIT compiler did not fail clearly", r)
        must(snapshot_tree(build) == before, "tool mismatch failure wrote files")
    finally:
        jitc.write_bytes(saved_jitc)


def test_native_driver_validation(work, installed):
    cli = installed / "bin/zincar"
    build = installed / ".build"
    manifest = build / "native-driver.json"
    driver = build / "zincar-native"
    must(manifest.is_file() and driver.is_file() and os.access(driver, os.X_OK),
         "fresh install is missing the standalone native driver")
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    must(metadata.get("schema") == 1 and metadata.get("target") == "macos-aarch64",
         "native driver manifest schema/target mismatch", metadata)
    saved_manifest = manifest.read_bytes()
    saved_driver = driver.read_bytes()
    script = write_script(work / "native-dispatch.zcr",
                          'use std.io\nfn main() i64 { io::println("native dispatch"); return 42; }\n')
    result = run_default(cli, script, cwd=work, timeout=30)
    must((result.returncode, result.stdout, result.stderr) == (42, b"native dispatch\n", b""),
         "installed native dispatch failed", result)
    cache = work / "mac native cache"
    cache.mkdir()
    cache.chmod(0o700)
    cache_env = {**os.environ, "ZINCAR_CACHE_DIR": str(cache), "ZINCAR_CACHE_DEBUG": "1"}
    first = run([str(cli), "run", "--cache", str(script)], cwd=work, env=cache_env, timeout=30)
    must((first.returncode, first.stdout) == (42, b"native dispatch\n") and
         b"run cache miss" in first.stderr,
         "installed run --cache first use was not a miss", first)
    second = run([str(cli), "run", "--cache", str(script)], cwd=work, env=cache_env, timeout=30)
    must((second.returncode, second.stdout) == (42, b"native dispatch\n") and
         b"run cache hit" in second.stderr,
         "installed run --cache second use was not a hit", second)
    for label, mutate in (
        ("stale", lambda: manifest.write_text(json.dumps({**metadata, "version": "0" * 64}),
                                             encoding="utf-8")),
        ("unsupported", lambda: manifest.write_text(json.dumps({**metadata, "target": "linux-x86_64"}),
                                                   encoding="utf-8")),
    ):
        try:
            mutate()
            reply = run_default(cli, script, cwd=work, timeout=30)
            must((reply.returncode, reply.stdout, reply.stderr) == (42, b"native dispatch\n", b""),
                 "native manifest " + label + " did not fall back to source JIT", reply)
        finally:
            manifest.write_bytes(saved_manifest)
    hidden = manifest.with_name("native-driver.json.hidden")
    manifest.rename(hidden)
    try:
        reply = run_default(cli, script, cwd=work, timeout=30)
        must((reply.returncode, reply.stdout) == (42, b"native dispatch\n"),
             "absent native manifest did not fall back to source JIT", reply)
    finally:
        hidden.rename(manifest)
    corrupt = bytearray(saved_driver)
    corrupt[-1] ^= 0x55
    driver.write_bytes(bytes(corrupt))
    try:
        before = snapshot_tree(build)
        reply = run_default(cli, script, cwd=work, timeout=30)
        must(reply.returncode == 1 and reply.stdout == b"" and
             b"installed native driver" in reply.stderr and
             b"python3 tools/bootstrap.py --install" in reply.stderr,
             "corrupt native driver did not fail closed", reply)
        must(snapshot_tree(build) == before, "corrupt native driver failure wrote files")
    finally:
        driver.write_bytes(saved_driver)
        driver.chmod(0o755)
    manifest.write_text("{", encoding="utf-8")
    try:
        reply = run_default(cli, script, cwd=work, timeout=30)
        must(reply.returncode == 1 and b"installed native driver" in reply.stderr,
             "corrupt native manifest did not fail closed", reply)
    finally:
        manifest.write_bytes(saved_manifest)
    opt_out = run([str(cli), "run", "--cache", str(script)], cwd=work, timeout=30,
                  env={**os.environ, "ZINCAR_NO_NATIVE_DISPATCH": "1"})
    must(opt_out.returncode == 1 and b"run --cache requires" in opt_out.stderr,
         "run --cache without native dispatch did not fail clearly", opt_out)


def test_migration_and_contract(work, installed):
    cli = installed / "bin/zincar"
    script = write_script(work / "value.zcr", "fn main() { return 42; }\n")
    build_before = snapshot_tree(installed / ".build")

    # Bare run is explicitly not project mode; a manifest must not silently select a file.
    proj = work / "project"
    (proj / "src").mkdir(parents=True)
    (proj / "zincar.pkg").write_text("name = demo\nentry = src/main.zcr\n")
    (proj / "src/main.zcr").write_text("fn main() { return 0; }\n")
    before_proj = snapshot_tree(proj)
    bare = run([str(cli), "run"], cwd=proj, timeout=30)
    must(bare.returncode == 2 and b"project mode" in bare.stderr and b"--native" in bare.stderr,
         "bare zincar run must distinguish single-file/project contract", bare)
    must(snapshot_tree(proj) == before_proj, "project tree changed")
    must(not (proj / ".build").exists(), "bare run wrote a project cache")
    # Project manifest is still available via the explicit legacy option.
    legacy_project = run([str(cli), "run", "--native"], cwd=proj, timeout=120)
    must(legacy_project.returncode == 0, "legacy --native project run failed", legacy_project)

    # Default run must not create .build/run; legacy --native explicitly uses the old route.
    before_default = snapshot_tree(installed / ".build")
    default = run_default(cli, script, cwd=work, timeout=30)
    must(default.returncode == 42 and default.stdout == b"" and default.stderr == b"",
         "default single-file run failed", default)
    must(snapshot_tree(installed / ".build") == before_default,
         "default single-file run changed installed tools/cache")
    native = run_native_option(cli, script, cwd=work, timeout=120)
    must(native.returncode == 42 and native.stdout == b"" and native.stderr == b"",
         "explicit --native run failed", native)
    stamp = installed / ".build/run/value.mkexe"
    must(stamp.is_file(), "explicit --native did not use the legacy mkexe cache")

    # Unsupported single-file options fail clearly without writing.
    for flags, text in (
        (("--target=linux-x86_64",), b"host macos-aarch64 (got --target=linux-x86_64)"),
        (("--backend=llvm",), b"requires the native backend"),
        (("--stack-guard",), b"does not support --stack-guard"),
        (("-o", "unexpected-output"), b"select build behavior"),
        (("--llvm-O=2",), b"select build behavior"),
        (("--bootstrap=auto",), b"select build behavior"),
    ):
        before = snapshot_tree(installed / ".build")
        r = run([str(cli), "run", *flags, str(script)], cwd=work, timeout=30)
        must(r.returncode == 2 and text in r.stderr,
             "unsupported single-file run option did not fail clearly", (flags, r))
        must(snapshot_tree(installed / ".build") == before,
             "refused single-file run wrote files")
        must(not (work / "unexpected-output").exists(), "refused single-file run created an output")

    # Old JIT-only switches are not part of the user contract.
    for flag in ("--jit", "--no-write"):
        r = run([str(cli), "run", flag, str(script)], cwd=work, timeout=30)
        must(r.returncode == 2 and r.stdout == b"",
             "removed JIT switch was not rejected", (flag, r))


def test_functions_branches_strings(work, installed):
    cli = installed / "bin/zincar"
    src = write_script(work / "complex.zcr",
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
        "        unsafe { sys_write(1, \"branch ok\\n\", 10); }\n"
        "        return 42;\n"
        "    }\n"
        "    unsafe { sys_write(1, \"branch bad\\n\", 11); }\n"
        "    return 1;\n"
        "}\n")
    jit = run_default(cli, src, cwd=work, timeout=30)
    must(jit.returncode == 42 and jit.stdout == b"branch ok\n" and jit.stderr == b"",
         "default JIT complex program mismatch", jit)
    jit_opt = run_default(cli, src, flags=("--opt",), cwd=work, timeout=30)
    must(jit_opt.returncode == 42 and jit_opt.stdout == jit.stdout and jit_opt.stderr == b"",
         "default JIT --opt complex program mismatch", jit_opt)
    native = run_native_option(cli, src, cwd=work, timeout=120)
    must(native.returncode == jit.returncode and native.stdout == jit.stdout,
         "default JIT/legacy native mismatch", native)
    c1 = installed / ".build/zincar1.aarch64"
    ir = run([str(c1), str(src), "--target=macos-aarch64", "--emit=ir",
              "--stdlib-root=" + str(installed / "lib"), "--source-cwd=" + str(installed)], timeout=30)
    must(ir.returncode == 0, "IR emission failed", ir)
    ir_path = work / "complex.ir"
    ir_path.write_bytes(ir.stdout)
    interp = run([sys.executable, str(installed / "ir/interp.py"), str(ir_path)], cwd=installed, timeout=30)
    must(interp.returncode == jit.returncode and interp.stdout == jit.stdout,
         "default JIT/IR interpreter mismatch", interp)


def test_safe_option(work, installed):
    cli = installed / "bin/zincar"
    src = write_script(work / "safe.zcr",
                       'use std.io\nfn main() i64 {\n'
                       '    return io::write_line(io::STDOUT, "safe");\n}\n')
    jit = run_default(cli, src, flags=("--safe",), cwd=work, timeout=30)
    native = run_native_option(cli, src, flags=("--safe",), cwd=work, timeout=120)
    must(jit.returncode == 0 and jit.stdout == b"safe\n" and jit.stderr == b"",
         "default JIT --safe failed", jit)
    must(native.returncode == jit.returncode and native.stdout == jit.stdout,
         "JIT --safe/legacy native mismatch", native)

    legacy = write_script(work / "legacy-raw.zcr",
                          "fn main() i64 { let storage = alloc(8); return 42; }\n")
    for runner in (run_default, run_native_option):
        for flags in (("--no-opt",), ("--opt",)):
            result = runner(cli, legacy, flags=(*flags, "--raw"), cwd=work, timeout=120)
            must((result.returncode, result.stdout, result.stderr) == (42, b"", b""),
                 "explicit raw mode must support legacy code", result)
            for opts in (flags, (*flags, "--safe")):
                checked = runner(cli, legacy, flags=opts, cwd=work, timeout=120)
                must(checked.returncode == 1 and b"requires an unsafe context" in checked.stderr,
                     "checked run accepted legacy naked allocation", checked)
        conflict = runner(cli, legacy, flags=("--raw", "--safe"), cwd=work, timeout=120)
        must(conflict.returncode == 2 and b"mutually exclusive" in conflict.stderr,
             "conflicting mode selection must fail before compilation", conflict)


def test_arguments_and_binary_stdio(work, installed):
    cli = installed / "bin/zincar"
    def default(src, *args, input_bytes=None):
        return run_default(cli, src, *args, input_bytes=input_bytes, cwd=work, timeout=30)
    def native(src, *args, input_bytes=None):
        return run_native_option(cli, src, *args, input_bytes=input_bytes, cwd=work, timeout=120)

    src = write_script(work / "mode-arguments.zcr", JIT_CONTRACT["ARGS_SCRIPT"])
    result = default(src, "--raw", "--safe")
    must((result.returncode, result.stdout, result.stderr) ==
         (42, b"--raw\n--safe\n", b""),
         "options after the script argument divider must be forwarded", result)
    JIT_CONTRACT["exercise"](work, default, run_native=native,
                             cache_snapshot=lambda: snapshot_tree(installed / ".build"))


def test_compile_error_crash_ctrl_c(work, installed):
    cli = installed / "bin/zincar"
    before = snapshot_tree(installed / ".build")
    bad = write_script(work / "bad.zcr", "fn main() { broken( }\n")
    r = run_default(cli, bad, cwd=work, timeout=30)
    must(r.returncode == 1 and b"bad.zcr" in r.stderr and b"Traceback" not in r.stderr,
         "compile error handling mismatch", r)
    must(snapshot_tree(installed / ".build") == before, "compile error wrote files")

    crash = write_script(work / "crash.zcr",
                         "fn main() {\n    var p = 0;\n    unsafe { return get64(p); }\n}\n")
    r = run_default(cli, crash, cwd=work, timeout=30)
    must(r.returncode == 139 and b"terminated by signal 11" in r.stderr and
         b"Traceback" not in r.stderr, "crash isolation mismatch", r)
    again = run_default(cli, write_script(work / "ok.zcr", "fn main() { return 0; }\n"),
                        cwd=work, timeout=30)
    must(again.returncode == 0, "CLI unusable after crash", again)

    block = write_script(work / "block.zcr",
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
    p = subprocess.Popen([str(cli), "run", str(block)], cwd=work,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, start_new_session=True)
    try:
        p.stdin.write(b"x")
        p.stdin.flush()
        first = p.stdout.read(1)
        must(first == b"x", "filter did not produce first byte before Ctrl-C")
        os.killpg(p.pid, signal.SIGINT)
        try:
            # Keep stdin open until SIGINT has terminated the command.
            # communicate() closes it and can instead let the script exit
            # normally on EOF before the signal has been handled.
            p.wait(timeout=10)
            out, err = p.communicate()
        except subprocess.TimeoutExpired:
            os.killpg(p.pid, signal.SIGKILL)
            out, err = p.communicate()
            raise AssertionError("JIT process did not stop after SIGINT")
        must(p.returncode == 130, "Ctrl-C should exit 130", (p.returncode, out, err))
        must(b"Traceback" not in err, "Ctrl-C exposed a Python traceback", err)
    finally:
        if p.poll() is None:
            os.killpg(p.pid, signal.SIGKILL)
            p.wait()


def test_concurrent_bridge_publication(work, installed):
    bridge = runpy.run_path(str(installed / "asm0" / "arm64_bridge.py"))
    # Match the bridge CLI, which resolves paths before selecting an anchor.
    # macOS temporary directories may spell /private/var as /var.
    src = (installed / "bootstrap" / "2026.12.14-02e0ba1" / "src" / "zincar" / "as.zcr").resolve()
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



def verify_installed_tree(work, installed, with_core):
    test_real_install_acceptance(work, installed)
    print("  ok relocated source install: read-only cwd/cache, sandbox, user file write")
    if (installed / "bootstrap.lock").exists():
        test_concurrent_bridge_publication(work, installed)
        print("  ok concurrent bridge publication preserves complete source")
    else:
        # The historical source bridge is not part of the native root.
        # Exercise that root's existing-output refusal on the live installation.
        before = snapshot_tree(installed / ".build")
        occupied = run(["sh", "tools/bootstrap.sh", "--toolchain", ".build"],
                       cwd=installed)
        must(occupied.returncode == 2 and b"Output already exists" in occupied.stderr,
             "native root accepted an occupied output directory", occupied)
        must(snapshot_tree(installed / ".build") == before,
             "native source export changed the installed toolchain")
        print("  ok native source export refuses to replace existing tools")
    test_uninstalled_and_tool_failures(work, installed)
    print("  ok missing tools / version mismatch refuse without writes")
    test_native_driver_validation(work, installed)
    print("  ok native driver validation, fallback and cache opt-out")
    test_migration_and_contract(work, installed)
    print("  ok single-file vs project mode, --native migration, option errors")
    test_functions_branches_strings(work, installed)
    print("  ok functions / branches / strings / IR parity")
    test_safe_option(work, installed)
    print("  ok --safe")
    fixture = ROOT / "tests/fixtures/owned-bytes.zcr"
    owned = run_default(installed / "bin/zincar", fixture,
                        flags=("--safe", "--opt"), cwd=work, timeout=30)
    must(owned.returncode == 42 and owned.stdout == b"" and owned.stderr == b"",
         "default JIT owned-byte borrow mismatch", owned)
    print("  ok checked owned-byte borrow")
    view = run_default(installed / "bin/zincar", ROOT / "tests/fixtures/owned-bytes-view.zcr",
                       flags=("--safe", "--opt"), cwd=work, timeout=30)
    must(view.returncode == 42 and view.stdout == b'{"name":"Ada","ok":true}' and not view.stderr,
         "default JIT scoped JSON input mismatch", view)

    test_arguments_and_binary_stdio(work, installed)
    print("  ok arguments / binary stdin-stdout / exit code")
    test_compile_error_crash_ctrl_c(work, installed)
    print("  ok compile error / crash isolation / Ctrl-C")
    if with_core:
        assembler_stdin = runpy.run_path(str(ROOT / "tests/assembler_stdin.py"))
        assembler_stdin["exercise"](installed / ".build/zincar-as.aarch64", cwd=installed)
        assembler_stdin["exercise_memory"](installed / ".build/zincar1.aarch64",
                                            "macos-aarch64", cwd=installed)
        # Stage the same fixture inventory as the Windows source install;
        # its Python oracles intentionally live in the pristine checkout.
        core = runpy.run_path(str(ROOT / "tests/core_acceptance.py"))
        for source in core["windows_sources"]():
            (installed / source).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / source, installed / source)
        core["run_core"](installed, [installed / "bin/zincar"],
                         compiler=installed / ".build/zincar1.aarch64",
                         native_fixture_driver=True, workers=3)


def retain_verified_driver(installed):
    """Retain only the already tested native driver and its comparison pair.

    The source install still takes place in the clean staged tree and is
    relocated before the complete acceptance. Never share mutable state or
    copy arbitrary cache entries into the pristine CI source checkout.
    """
    dest = ROOT / ".build"
    names = (
        "zincar-native", "native-driver.json",
        "zincar1.aarch64", "zincar1.base.aarch64", "zincar-as.aarch64",
        "test/zincar1", "test/zincar-as", "test/zincar-be",
    )
    if os.path.lexists(dest):
        print("  native driver retention unavailable: destination already exists")
        return
    source = installed / ".build"
    if not source.is_dir() or source.is_symlink():
        print("  native driver retention unavailable: source cache missing or unsafe")
        return
    for name in names:
        p = source / name
        if not p.is_file() or p.is_symlink() or p.parent.is_symlink():
            print("  native driver retention unavailable: missing or unsafe " + name)
            return
    launcher = runpy.run_path(str(ROOT / "bin/zincar"))
    driver, status, detail = launcher["validate_native_driver"](ROOT, source, "macos-aarch64")
    must(status == "ok" and driver is not None,
         "tested native driver cannot be validated for retention", (status, detail))
    stage = pathlib.Path(tempfile.mkdtemp(prefix=".ci-approved-tools-", dir=ROOT))
    try:
        for name in names:
            target = stage / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target)
            must(launcher["_native_sha256"](source / name) == launcher["_native_sha256"](target),
                 "retained tool bytes differ: " + name)
        driver, status, detail = launcher["validate_native_driver"](ROOT, stage, "macos-aarch64")
        must(status == "ok" and driver is not None,
             "retained driver cannot be validated", (status, detail))
        must(not os.path.lexists(dest), "retained tool destination appeared")
        stage.rename(dest)
        print("  retained independently tested Apple Silicon native driver and comparison tools")
    finally:
        if stage.exists():
            shutil.rmtree(stage)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--with-core", action="store_true",
                        help="reuse the freshly installed pair for native core acceptance")
    parser.add_argument("--prepared-root", type=pathlib.Path,
                        help="relocate and test an already prepared exact-HEAD install")
    parser.add_argument("--retain-verified-driver", action="store_true",
                        help="after a fresh complete acceptance, retain only verified CI tools")
    args = parser.parse_args()
    if args.retain_verified_driver and (not args.with_core or args.prepared_root is not None):
        parser.error("--retain-verified-driver requires a fresh install with --with-core")
    skip_if_not_apple_silicon()
    with tempfile.TemporaryDirectory(prefix="zincar-installed-jit-") as d:
        work = pathlib.Path(d)
        if args.prepared_root is not None:
            prepared = args.prepared_root.resolve(strict=True)
            if not (prepared / ".build").is_dir():
                raise SystemExit("prepared install is missing .build/")
            if snapshot_tree(prepared / ".build") == []:
                raise SystemExit("prepared install .build/ is empty")
            original = stage_checkout(work / "installed")
            shutil.copytree(prepared / ".build", original / ".build")
            installed = original.rename(work / "relocated installed tree").resolve()
            verify_installed_tree(work, installed, args.with_core)
        else:
            original = install_checkout(stage_checkout(work / "installed"))
            installed = original.rename(work / "relocated installed tree").resolve()
            verify_installed_tree(work, installed, args.with_core)
            if args.retain_verified_driver:
                retain_verified_driver(installed)
    print("INSTALLED JIT PASS")


if __name__ == "__main__":
    main()
