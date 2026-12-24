#!/usr/bin/env python3
"""Real Linux source-install, anonymous execution and zero-write acceptance."""
import argparse
import ctypes
import errno
import json
import os
from pathlib import Path
import shutil
import platform
import runpy
import stat
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def write_denied(argv):
    # Linux Landlock ABI (syscall numbers shared by x86-64 and AArch64). No rules means filesystem mutations are
    # denied outside anonymous objects, including attempts to write elsewhere
    # than the source/install tree. Support older Landlock ABIs explicitly.
    libc = ctypes.CDLL(None, use_errno=True)
    libc.syscall.restype = ctypes.c_long
    abi = libc.syscall(444, 0, 0, 1)  # landlock_create_ruleset VERSION
    if abi < 1:
        return False
    handled = (1 << 1) | sum(1 << i for i in range(4, 13))
    if abi >= 2:
        handled |= 1 << 13
    if abi >= 3:
        handled |= 1 << 14
    attrs = ctypes.c_uint64(handled)
    fd = libc.syscall(444, ctypes.byref(attrs), ctypes.sizeof(attrs), 0)
    if fd < 0:
        raise OSError(ctypes.get_errno(), "landlock_create_ruleset")
    try:
        if libc.prctl(38, 1, 0, 0, 0) or libc.syscall(446, fd, 0):
            raise OSError(ctypes.get_errno(), "landlock_restrict_self")
    finally:
        os.close(fd)
    assert_write_denied(argv)

def assert_write_denied(argv):
    try:
        fd = os.open("jit-write-must-deny", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    except OSError as exc:
        if exc.errno not in (errno.EACCES, errno.EPERM, errno.EROFS):
            raise
    else:
        os.close(fd)
        os.unlink("jit-write-must-deny")
        raise AssertionError("test kernel sandbox did not deny file creation")
    os.execv(argv[0], argv)


def native_dispatch_and_cache_acceptance(work, installed, target, existing):
    """Exercise installed bin/zincar dispatch, validation fallback and --cache."""
    if target != "linux-x86_64":
        return
    run, must, snapshot = existing["run"], existing["must"], existing["snapshot_tree"]
    build = installed / ".build"
    cli = installed / "bin/zincar"
    manifest = build / "native-driver.json"
    driver = build / "zincar-native"
    must(manifest.is_file() and driver.is_file() and os.access(driver, os.X_OK),
         "bootstrap --install did not publish the standalone native driver")
    metadata = json.loads(manifest.read_text(encoding="utf-8"))
    must(metadata.get("schema") == 1 and metadata.get("target") == target,
         "native driver manifest schema/target mismatch", metadata)
    saved_manifest = manifest.read_bytes()
    saved_driver = driver.read_bytes()

    cwd = work / "dispatch cwd"
    cwd.mkdir()
    shim = work / "dispatch interpreter"
    shim.mkdir()
    (shim / "python3").symlink_to(sys.executable)
    env = dict(os.environ, PATH=str(shim))
    script = cwd / "dispatch.zcr"
    script.write_text('use std.io\nfn main() i64 {\n'
                      '    io::println("dispatch ok");\n    return 42;\n}\n', encoding="utf-8")
    moved = []
    for name in ("zincar1", "zincar-as", "jit-linux-tools.json"):
        path = build / name
        if path.exists():
            hidden = build / (name + ".dispatch-hidden")
            path.rename(hidden)
            moved.append((hidden, path))
    try:
        # With the source compiler/assembler/JIT manifest hidden, only the
        # validated standalone driver can satisfy default run/build/check.
        r = run([str(cli), "run", str(script)], cwd=cwd, env=env, timeout=30)
        must((r.returncode, r.stdout, r.stderr) == (42, b"dispatch ok\n", b""),
             "bin/zincar default run did not dispatch to the native driver", r)
        app = cwd / "dispatched"
        built = run([str(cli), "build", str(script), "-o", str(app)], cwd=cwd, env=env, timeout=60)
        must(built.returncode == 0 and built.stdout == b"" and built.stderr == b"" and app.is_file(),
             "bin/zincar build did not dispatch to the native driver", built)
        app_run = run([str(app)], cwd=cwd, env=env, timeout=30)
        must((app_run.returncode, app_run.stdout, app_run.stderr) == (42, b"dispatch ok\n", b""),
             "dispatched build artifact behavior mismatch", app_run)
        checked = run([str(cli), "check", str(script)], cwd=cwd, env=env, timeout=60)
        must(checked.returncode == 0 and checked.stdout == b"" and checked.stderr == b"",
             "bin/zincar check did not dispatch to the native driver", checked)

        # Opt-in cache: miss/hit, args independence, source/include change,
        # flag change, corruption recovery, concurrency and no default writes.
        cache = work / "native run cache"
        cache.mkdir()
        cache.chmod(0o700)
        cache_env = dict(env, ZINCAR_CACHE_DIR=str(cache), ZINCAR_CACHE_DEBUG="1")
        include = cwd / "part.zcr"
        include.write_text('fn part() i64 { return 40; }\n', encoding="utf-8")
        cached_src = cwd / "cached.zcr"
        cached_src.write_text('use std.io\nuse std.args\ninclude "part.zcr";\n'
                              'fn main() i64 {\n'
                              '    if (args::count() > 1) { io::println(args::get(1)); }\n'
                              '    return part() + 2;\n}\n', encoding="utf-8")
        first = run([str(cli), "run", "--cache", "cached.zcr", "--", "one"],
                    cwd=cwd, env=cache_env, timeout=60)
        must((first.returncode, first.stdout) == (42, b"one\n") and b"run cache miss" in first.stderr,
             "native run --cache first use was not a clean miss", first)
        second = run([str(cli), "run", "--cache", "cached.zcr", "--", "two"],
                     cwd=cwd, env=cache_env, timeout=60)
        must((second.returncode, second.stdout) == (42, b"two\n") and b"run cache hit" in second.stderr,
             "native run --cache did not hit for another argument list", second)
        entries = sorted(cache.glob("*.zrun"))
        must(len(entries) == 1, "cache did not publish exactly one argument-independent entry", entries)
        must(stat.S_IMODE(entries[0].stat().st_mode) == 0o600,
             "cache entry permissions are not 0600")
        must(not any(p.name.startswith(".tmp.") for p in cache.iterdir()),
             "cache left temporary files after publication")

        include.write_text('fn part() i64 { return 41; }\n', encoding="utf-8")
        changed = run([str(cli), "run", "--cache", "cached.zcr"], cwd=cwd, env=cache_env, timeout=60)
        must((changed.returncode, changed.stdout) == (43, b"") and b"run cache miss" in changed.stderr,
             "cache reused an entry after an included source changed", changed)
        hit_changed = run([str(cli), "run", "--cache", "cached.zcr"], cwd=cwd, env=cache_env, timeout=60)
        must(hit_changed.returncode == 43 and b"run cache hit" in hit_changed.stderr,
             "cache did not hit after refreshing a changed include", hit_changed)

        stack_run = run([str(cli), "run", "--cache", "--stack=64MiB", "cached.zcr"],
                        cwd=cwd, env=cache_env, timeout=60)
        must(stack_run.returncode == 43 and b"run cache miss" in stack_run.stderr,
             "cache ignored a changed compiler flag", stack_run)
        stack_hit = run([str(cli), "run", "--cache", "--stack=64MiB", "cached.zcr"],
                        cwd=cwd, env=cache_env, timeout=60)
        must(stack_hit.returncode == 43 and b"run cache hit" in stack_hit.stderr,
             "cache missed an unchanged flag combination", stack_hit)

        cached_src.write_text('fn main() i64 { return 44; }\n', encoding="utf-8")
        source_changed = run([str(cli), "run", "--cache", "cached.zcr"],
                             cwd=cwd, env=cache_env, timeout=60)
        must(source_changed.returncode == 44 and b"run cache miss" in source_changed.stderr,
             "cache reused an entry after the main source changed", source_changed)

        bad_cache = work / "corrupt cache"
        bad_cache.mkdir()
        bad_cache.chmod(0o700)
        bad_env = dict(env, ZINCAR_CACHE_DIR=str(bad_cache), ZINCAR_CACHE_DEBUG="1")
        must(run([str(cli), "run", "--cache", "cached.zcr"], cwd=cwd, env=bad_env).returncode == 44,
             "seed corrupt-cache fixture failed")
        bad_entry = next(bad_cache.glob("*.zrun"))
        corrupt = bytearray(bad_entry.read_bytes())
        corrupt[-1] ^= 0x55
        bad_entry.write_bytes(bytes(corrupt))
        recovered = run([str(cli), "run", "--cache", "cached.zcr"], cwd=cwd, env=bad_env, timeout=60)
        must(recovered.returncode == 44 and b"run cache miss" in recovered.stderr,
             "corrupt cached artifact was not rejected and rebuilt", recovered)
        recovered_hit = run([str(cli), "run", "--cache", "cached.zcr"], cwd=cwd, env=bad_env, timeout=60)
        must(recovered_hit.returncode == 44 and b"run cache hit" in recovered_hit.stderr,
             "cache was not repaired after corruption fallback", recovered_hit)
        bad_entry.write_bytes(b"not a cache entry")
        header_bad = run([str(cli), "run", "--cache", "cached.zcr"], cwd=cwd, env=bad_env, timeout=60)
        must(header_bad.returncode == 44 and b"run cache miss" in header_bad.stderr,
             "damaged cache header was not rejected", header_bad)

        conc_cache = work / "concurrent cache"
        conc_cache.mkdir()
        conc_cache.chmod(0o700)
        conc_env = dict(env, ZINCAR_CACHE_DIR=str(conc_cache), ZINCAR_CACHE_DEBUG="1")
        conc_src = cwd / "concurrent.zcr"
        conc_src.write_text('use std.io\nfn fib(n: i64) i64 {\n'
                            '    if (n < 2) { return n; }\n'
                            '    return fib(n - 1) + fib(n - 2);\n}\n'
                            'fn main() i64 {\n'
                            '    var i = 0;\n    var s = 0;\n'
                            '    while (i < 4000) { s = (s + fib(8)) % 65536; i = i + 1; }\n'
                            '    io::println(f"{s}");\n    return 42;\n}\n', encoding="utf-8")
        procs = [subprocess.Popen([str(cli), "run", "--cache", "concurrent.zcr"],
                                  cwd=cwd, env=conc_env, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE)
                 for _ in range(4)]
        replies = [p.communicate(timeout=120) + (p.returncode,) for p in procs]
        for out, err, code in replies:
            must(code == 42 and out == b"18464\n" and
                 (b"run cache hit" in err or b"run cache miss" in err),
                 "concurrent cache writer produced a wrong result", (code, out, err))
        must(not any(p.name.startswith(".tmp.") for p in conc_cache.iterdir()),
             "concurrent cache publication left temporary files")
        conc_entries = list(conc_cache.glob("*.zrun"))
        must(len(conc_entries) == 1, "concurrent writers published multiple entries", conc_entries)
        conc_hit = run([str(cli), "run", "--cache", "concurrent.zcr"], cwd=cwd, env=conc_env, timeout=60)
        must(conc_hit.returncode == 42 and b"run cache hit" in conc_hit.stderr,
             "cache entry was not usable after concurrent writers", conc_hit)

        empty_cache = work / "untouched cache"
        empty_cache.mkdir()
        empty_cache.chmod(0o700)
        default_env = dict(env, ZINCAR_CACHE_DIR=str(empty_cache))
        default = run([str(cli), "run", str(script)], cwd=cwd, env=default_env, timeout=30)
        must((default.returncode, default.stdout, default.stderr) == (42, b"dispatch ok\n", b""),
             "default run failed with a cache directory configured", default)
        must(list(empty_cache.iterdir()) == [],
             "default run without --cache wrote to the cache directory", list(empty_cache.iterdir()))
    finally:
        for hidden, path in moved:
            if hidden.exists():
                hidden.rename(path)

    # Validation/fallback behavior after the source tools and manifest return.
    probe = cwd / "validation.zcr"
    probe.write_text('use std.io\nfn main() i64 { io::println("fallback"); return 42; }\n',
                     encoding="utf-8")
    def fallback_ok(label):
        reply = run([str(cli), "run", str(probe)], cwd=cwd, env=env, timeout=60)
        must((reply.returncode, reply.stdout, reply.stderr) == (42, b"fallback\n", b""),
             "native driver fallback failed: " + label, reply)

    stale = dict(metadata, version="0" * 64)
    manifest.write_text(json.dumps(stale), encoding="utf-8")
    try:
        fallback_ok("stale manifest")
        must(manifest.read_text(encoding="utf-8") == json.dumps(stale),
             "stale native manifest was silently repaired")
    finally:
        manifest.write_bytes(saved_manifest)

    hidden_manifest = manifest.with_name("native-driver.json.hidden")
    manifest.rename(hidden_manifest)
    try:
        fallback_ok("absent manifest")
        must(not manifest.exists(), "fallback recreated the absent native manifest")
    finally:
        hidden_manifest.rename(manifest)

    unsupported = dict(metadata, target="macos-aarch64")
    manifest.write_text(json.dumps(unsupported), encoding="utf-8")
    try:
        fallback_ok("unsupported target manifest")
    finally:
        manifest.write_bytes(saved_manifest)

    corrupt_bytes = bytearray(saved_driver)
    corrupt_bytes[-1] ^= 0x55
    driver.write_bytes(bytes(corrupt_bytes))
    try:
        before = snapshot(build)
        reply = run([str(cli), "run", str(probe)], cwd=cwd, env=env, timeout=30)
        must(reply.returncode == 1 and reply.stdout == b"" and
             b"installed native driver" in reply.stderr and
             b"python3 tools/bootstrap.py --install" in reply.stderr,
             "corrupt native driver did not fail closed with reinstall guidance", reply)
        must(snapshot(build) == before, "corrupt native driver failure wrote files")
    finally:
        driver.write_bytes(saved_driver)
        driver.chmod(0o755)

    manifest.write_text("{", encoding="utf-8")
    try:
        reply = run([str(cli), "run", str(probe)], cwd=cwd, env=env, timeout=30)
        must(reply.returncode == 1 and b"installed native driver" in reply.stderr and
             b"python3 tools/bootstrap.py --install" in reply.stderr,
             "corrupt native manifest did not fail closed", reply)
    finally:
        manifest.write_bytes(saved_manifest)

    opt_out_env = dict(env, ZINCAR_NO_NATIVE_DISPATCH="1")
    fallback = run([str(cli), "run", str(probe)], cwd=cwd, env=opt_out_env, timeout=60)
    must((fallback.returncode, fallback.stdout) == (42, b"fallback\n"),
         "ZINCAR_NO_NATIVE_DISPATCH fallback failed", fallback)
    cache_refused = run([str(cli), "run", "--cache", str(probe)], cwd=cwd, env=opt_out_env, timeout=30)
    must(cache_refused.returncode == 1 and b"run --cache requires" in cache_refused.stderr,
         "run --cache without native dispatch did not fail clearly", cache_refused)
    print("  ok installed native dispatch, validation fallback and opt-in run cache")


def build_native_driver(work, installed, target, existing):
    """Independently build the hosted driver from source for the cold proof."""
    must = existing["must"]
    clang = shutil.which("clang")
    must(clang, "clang is required to build the standalone native driver")
    asm = work / "native-driver.s"
    module_flags = [
        "--module-source=tools/native_driver_core.zcr",
        "--module-source=compiler/stack_model.zcr",
        "--module-source=compiler/stack.zcr",
        "--module-source=compiler/as_arm64.zcr",
        "--module-source=compiler/as_span.zcr",
        "--module-source=compiler/as_symbol_sizes.zcr",
        "--module-source=compiler/as_branch.zcr",
    ]
    emit = existing["run"](
        [str(installed / "bin/zincar"), "emit-c-abi", "tools/native_driver_cabi.zcr",
         "--raw", "--target=" + target, *module_flags],
        cwd=installed, timeout=180)
    must(emit.returncode == 0 and emit.stdout,
         "native driver C-ABI emission failed", emit)
    asm.write_bytes(emit.stdout)
    driver = work / "native-driver"
    link = existing["run"](
        [clang, "-O2", "-static", "-Wl,-z,noexecstack",
         str(installed / "tools/native_driver_host.c"), str(asm), "-o", str(driver)],
        cwd=work, timeout=180)
    must(link.returncode == 0, "native driver link failed", link)
    return driver


def native_driver_acceptance(work, installed, target, existing, *, reuse_verified=False):
    """Exercise the standalone driver in a clean isolated installation."""
    if target != "linux-x86_64":
        print("  note: standalone native single-binary run proof covers Linux x86-64")
        return
    must = existing["must"]
    if reuse_verified:
        # The daily install phase has just built this driver from the verified
        # current pair. Validate the unchanged release binary before copying
        # it; the cold route and strict native_driver suite still build from
        # source independently, and all clean-user tests below run unchanged.
        cache = installed / ".build"
        manifest = cache / "native-driver.json"
        must(cache.is_dir() and not cache.is_symlink() and manifest.is_file()
             and not manifest.is_symlink(), "prepared driver manifest is not regular")
        pinned_manifest = manifest.read_bytes()
        validate = runpy.run_path(str(installed / "bin/zincar"))["validate_native_driver"]
        driver, status, detail = validate(installed, cache, target)
        must(status == "ok" and driver is not None, "prepared native driver validation failed", detail)
        driver = Path(driver)
        must(driver.is_file() and not driver.is_symlink(), "prepared driver is not regular")
        pinned_driver = driver.read_bytes()
    else:
        driver = build_native_driver(work, installed, target, existing)

    native_bin = work / "native bin"
    native_bin.mkdir()
    native_cli = native_bin / "zincar"
    shutil.copyfile(driver, native_cli)
    os.chmod(native_cli, 0o755)
    if reuse_verified:
        expected = json.loads(pinned_manifest)["tool"]
        import hashlib
        must(manifest.read_bytes() == pinned_manifest and driver.read_bytes() == pinned_driver
             and native_cli.read_bytes() == pinned_driver and len(pinned_driver) == expected["size"]
             and hashlib.sha256(pinned_driver).hexdigest() == expected["sha256"],
             "prepared native driver changed while copying")
        print("  reused verified same-run installed driver for clean-user acceptance")
    must(sorted(os.listdir(native_bin)) == ["zincar"],
         "clean native bin directory has unexpected files", list(native_bin.iterdir()))

    native_cwd = work / "native cwd"
    native_cwd.mkdir()
    tmp_probe = work / "native tmp"
    tmp_probe.mkdir()
    helper = native_cwd / "helper.zcr"
    helper.write_text("fn value() i64 { return 40 + 2; }\n", encoding="utf-8")
    stdapp = native_cwd / "stdapp.zcr"
    stdapp.write_text(
        'use std.io\nuse std.math\ninclude "helper.zcr";\n'
        'fn main() i64 {\n'
        '    if (io::write_line(io::STDOUT, "native std") != 0) { return 1; }\n'
        '    if (math::f64_sqrt(4611686018427387904) != 4609047870845172685) { return 2; }\n'
        '    if (value() != 42) { return 3; }\n'
        '    return 42;\n'
        '}\n', encoding="utf-8")
    jit_contract = runpy.run_path(str(ROOT / "tests/jit_contract.py"))
    args_src = native_cwd / "args with space.zcr"
    args_src.write_text(jit_contract["ARGS_SCRIPT"], encoding="utf-8")
    filter_src = native_cwd / "filter.zcr"
    filter_src.write_text(jit_contract["FILTER_SCRIPT"], encoding="utf-8")
    env = {"PATH": str(native_bin), "TMPDIR": str(tmp_probe),
           "TMP": str(tmp_probe), "TEMP": str(tmp_probe)}
    before = (existing["snapshot_tree"](native_cwd),
              existing["snapshot_tree"](installed),
              existing["snapshot_tree"](native_bin),
              existing["snapshot_tree"](tmp_probe))

    clean = existing["run"](["zincar", "run", "stdapp.zcr"],
                            cwd=native_cwd, env=env, timeout=60)
    must(clean.returncode == 42 and clean.stdout == b"native std\n" and not clean.stderr,
         "standalone native driver std.io/std.math/local include run failed", clean)
    argv = ("--raw", "with space", "", "-", "unicodé")
    expected = "--raw\nwith space\n\n-\nunicodé\n".encode()
    args_run = existing["run"](
        [str(native_cli), "run", "--safe", "--opt", str(args_src), "--", *argv],
        cwd=native_cwd, env=env, timeout=60)
    must(args_run.returncode == 42 and args_run.stdout == expected and not args_run.stderr,
         "standalone native driver argv forwarding failed", args_run)
    for data in (b"", b"hello filter\nline2", bytes(range(256)) * 20):
        filt = existing["run"](
            [str(native_cli), "run", str(filter_src)], cwd=native_cwd, env=env,
            input_bytes=data, timeout=60)
        must((filt.returncode, filt.stdout, filt.stderr) == (0, data, b""),
             "standalone native driver binary stdio failed", filt)
    for option in ("--target=macos-aarch64", "--backend=llvm", "--stack=auto", "--stack-guard"):
        invalid = existing["run"]([str(native_cli), "run", option, "stdapp.zcr"],
                                  cwd=native_cwd, env=env, timeout=60)
        must(invalid.returncode == 2 and b"JIT" in invalid.stderr and not invalid.stdout,
             "standalone native driver invalid option", invalid)
    out_reject = existing["run"](
        [str(native_cli), "run", "-o", "unexpected", "stdapp.zcr"],
        cwd=native_cwd, env=env, timeout=60)
    must(out_reject.returncode == 2 and b"select build behavior" in out_reject.stderr,
         "standalone native driver rejected -o", out_reject)

    # First-use filesystem write denial with the copied binary alone.
    cli_args = [str(native_cli), "run", "stdapp.zcr"]
    prefix = [sys.executable, "-I", "-B", __file__]
    blocked = existing["run"]([*prefix, "--write-denied", *cli_args],
                              cwd=native_cwd, env=env, timeout=60)
    if blocked.returncode == 77:
        bwrap = shutil.which("bwrap")
        must(bwrap, "no Landlock or bubblewrap available for strict Linux write-denial test")
        blocked = existing["run"](
            [bwrap, "--ro-bind", "/", "/", "--chdir", str(native_cwd), "--",
             *prefix, "--assert-write-denied", *cli_args],
            cwd=native_cwd, env=env, timeout=60)
    must(blocked.returncode == 42 and blocked.stdout == b"native std\n" and not blocked.stderr,
         "standalone native driver run under filesystem write denial failed", blocked)

    # Reuse the installed-JIT script/crash/Ctrl-C contract against the binary.
    native_tree = work / "native tree"
    (native_tree / "bin").mkdir(parents=True)
    (native_tree / "bin/zincar").symlink_to(native_cli)
    ctrl_work = work / "native ctrl"
    ctrl_work.mkdir()
    existing["test_compile_error_crash_ctrl_c"](ctrl_work, native_tree)

    after = (existing["snapshot_tree"](native_cwd),
             existing["snapshot_tree"](installed),
             existing["snapshot_tree"](native_bin),
             existing["snapshot_tree"](tmp_probe))
    must(after == before, "standalone native driver wrote files/cache/temp")
    must(not (native_cwd / "unexpected").exists(), "rejected -o created a file")
    print("  ok standalone native single-binary run, write denial and signals")


def main(argv):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed-root", type=Path,
                        help="disposable source-installed checkout to reuse instead of reinstalling")
    parser.add_argument("--reuse-verified-driver", action="store_true",
                        help="reuse the freshly installed and validated driver in the prepared daily lane")
    args = parser.parse_args(argv)
    machine = platform.machine()
    target = {"x86_64": "linux-x86_64", "aarch64": "linux-aarch64"}.get(machine)
    if platform.system() != "Linux" or target is None:
        print("SKIP: native installed Linux JIT test needs Linux x86-64 or AArch64")
        return
    if target == "linux-aarch64" and args.installed_root is None:
        parser.error("AArch64 needs --installed-root with verified cross-installed tools")
    if args.reuse_verified_driver and (target != "linux-x86_64" or args.installed_root is None):
        parser.error("--reuse-verified-driver requires a prepared Linux x86-64 installation")
    existing = runpy.run_path(str(ROOT / "tests/jit.py"))
    run = existing["run"]
    must = existing["must"]
    stage = existing["stage_checkout"]
    snapshot = existing["snapshot_tree"]
    with tempfile.TemporaryDirectory(prefix="zincar-linux-jit-") as tmp:
        work = Path(tmp)
        isolated = work / "fresh working dir !"
        isolated.mkdir()
        script = isolated / "first use.zcr"
        helper = isolated / "value.zcr"
        helper.write_text('fn value() i64 { return 42; }\n', encoding="utf-8")
        script.write_text('use std.io\ninclude "value.zcr";\n'
                          'fn main() i64 { io::write_line(1, "installed"); return value(); }\n',
                          encoding="utf-8")
        if args.installed_root is not None:
            installed = args.installed_root.resolve()
        else:
            checkout = stage(work / "source before installation")
            uninstalled = run([checkout / "bin/zincar", "run", script.name], cwd=isolated)
            must(uninstalled.returncode == 1 and b"tools are missing" in uninstalled.stderr,
                 "run on uninstalled source must refuse without bootstrapping", uninstalled)
            must(not (checkout / ".build").exists(), "uninstalled run wrote .build")
            install = run([sys.executable, "-I", "-B", "tools/bootstrap.py", "--install"],
                          cwd=checkout, timeout=360)
            must(install.returncode == 0, "Linux source installation failed", install)
            installed = checkout.rename(work / "relocated install !")
        cli = installed / "bin/zincar"
        # PATH provides only Python for the existing launcher. No clang,
        # system assembler or tool bootstrap shell is discoverable.
        shim = work / "driver interpreter only"
        shim.mkdir()
        (shim / "python3").symlink_to(sys.executable)
        env = dict(os.environ, PATH=str(shim))
        before = (snapshot(work), snapshot(installed))
        cli_args = [str(cli), "run", script.name, "--"]
        prefix = [sys.executable, "-I", "-B", __file__]
        blocked = run([*prefix, "--write-denied", *cli_args], cwd=isolated, env=env, timeout=60)
        if blocked.returncode == 77:
            bwrap = shutil.which("bwrap")
            must(bwrap, "no Landlock or bubblewrap available for strict Linux write-denial test")
            blocked = run([bwrap, "--ro-bind", "/", "/", "--chdir", str(isolated), "--",
                           *prefix, "--assert-write-denied", *cli_args],
                          cwd=isolated, env=env, timeout=60)
        must(blocked.returncode == 42 and blocked.stdout == b"installed\n" and not blocked.stderr,
             "first anonymous execution under filesystem write denial failed", blocked)
        must((snapshot(work), snapshot(installed)) == before, "native JIT wrote files")
        # Source installs keep a sealed image only in memory; program-requested
        # I/O outside the tool still works when the caller allows it.
        io_script = work / "user-write.zcr"
        io_script.write_text(existing["WRITE_SCRIPT"], encoding="utf-8")
        dst = work / "program-output"
        r = existing["run_default"](cli, io_script, str(dst), cwd=isolated)
        must(r.returncode == 7 and dst.read_bytes() == b"hello file\n",
             "program-owned output must remain possible", r)
        for option in ("--target=macos-aarch64", "--backend=llvm", "--stack=auto", "--stack-guard"):
            invalid = run([cli, "run", option, script.name], cwd=isolated)
            must(invalid.returncode == 2 and b"JIT" in invalid.stderr, "invalid JIT option", invalid)
        manifest = installed / ".build/jit-linux-tools.json"
        saved = manifest.read_bytes()
        manifest_obj = json.loads(saved)
        must(manifest_obj["target"] == target, "installation is for the wrong architecture")
        manifest_obj["target"] = "linux-aarch64" if target == "linux-x86_64" else "linux-x86_64"
        foreign_manifest = json.dumps(manifest_obj)
        manifest.write_text(foreign_manifest, encoding="utf-8")
        source_env = dict(env, ZINCAR_NO_NATIVE_DISPATCH="1")
        stale = run([cli, "run", script.name], cwd=isolated, env=source_env)
        must(stale.returncode == 1 and b"version mismatch" in stale.stderr,
             "mismatched installed tools must be rejected", stale)
        must(manifest.read_text(encoding="utf-8") == foreign_manifest, "failed run silently repaired install")
        manifest.write_bytes(saved)
        # These common native fixtures compare exact argv, all byte values,
        # checked execution, fault/exit, and interactive SIGINT behavior.
        existing["test_safe_option"](work, installed)
        existing["test_arguments_and_binary_stdio"](work, installed)
        existing["test_compile_error_crash_ctrl_c"](work, installed)
        native_dispatch_and_cache_acceptance(work, installed, target, existing)
        native_driver_acceptance(work, installed, target, existing,
                                 reuse_verified=args.reuse_verified_driver)
    print(f"INSTALLED LINUX JIT PASS ({target})")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--write-denied":
        if write_denied(sys.argv[2:]) is False:
            sys.exit(77)
    elif len(sys.argv) > 1 and sys.argv[1] == "--assert-write-denied":
        assert_write_denied(sys.argv[2:])
    else:
        main(sys.argv[1:])
