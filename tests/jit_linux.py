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


def native_driver_acceptance(work, installed, target, existing):
    """Build the standalone native driver and exercise its clean `run` path."""
    if target != "linux-x86_64":
        print("  note: standalone native single-binary run proof covers Linux x86-64")
        return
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

    native_bin = work / "native bin"
    native_bin.mkdir()
    native_cli = native_bin / "zincar"
    shutil.copyfile(driver, native_cli)
    os.chmod(native_cli, 0o755)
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
    args = parser.parse_args(argv)
    machine = platform.machine()
    target = {"x86_64": "linux-x86_64", "aarch64": "linux-aarch64"}.get(machine)
    if platform.system() != "Linux" or target is None:
        print("SKIP: native installed Linux JIT test needs Linux x86-64 or AArch64")
        return
    if target == "linux-aarch64" and args.installed_root is None:
        parser.error("AArch64 needs --installed-root with verified cross-installed tools")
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
        stale = run([cli, "run", script.name], cwd=isolated)
        must(stale.returncode == 1 and b"version mismatch" in stale.stderr,
             "mismatched installed tools must be rejected", stale)
        must(manifest.read_text(encoding="utf-8") == foreign_manifest, "failed run silently repaired install")
        manifest.write_bytes(saved)
        # These common native fixtures compare exact argv, all byte values,
        # checked execution, fault/exit, and interactive SIGINT behavior.
        existing["test_safe_option"](work, installed)
        existing["test_arguments_and_binary_stdio"](work, installed)
        existing["test_compile_error_crash_ctrl_c"](work, installed)
        native_driver_acceptance(work, installed, target, existing)
    print(f"INSTALLED LINUX JIT PASS ({target})")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--write-denied":
        if write_denied(sys.argv[2:]) is False:
            sys.exit(77)
    elif len(sys.argv) > 1 and sys.argv[1] == "--assert-write-denied":
        assert_write_denied(sys.argv[2:])
    else:
        main(sys.argv[1:])
