"""Verify the native build driver's shared Linux, macOS ARM64 and Windows x64 text paths."""
import argparse
import json
import os
import pathlib
import platform
import subprocess
import sys
import tempfile
from statistics import median
from time import perf_counter_ns


def run(argv, cwd, expected=0, env=None):
    res = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         env=env)
    assert res.returncode == expected, (argv, res.returncode, res.stdout, res.stderr)
    return res


def logged_tool(work, kind, binary):
    script = work / kind
    script.write_text(f"""#!{sys.executable}
import json, os, sys
with open({str(work / (kind + ".log"))!r}, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
os.execv({binary!r}, [{binary!r}] + sys.argv[1:])
""", encoding="utf-8")
    script.chmod(0o755)
    return str(script)


def check(driver, compiler, assembler):
    linux = platform.system() == "Linux" and platform.machine() == "x86_64"
    mac = platform.system() == "Darwin" and platform.machine() == "arm64"
    hosts = ["linux-x86_64", "macos-aarch64", "windows-x86_64", "macos-x86_64"]
    modes = {hosts[0]: "--emit=elf-asm", hosts[1]: "--emit=asm", hosts[2]: "--emit=coff-asm"}
    with tempfile.TemporaryDirectory(prefix="zincar-shared-driver-") as d:
        work = pathlib.Path(d)
        (work / "compute.zcr").write_text("fn main() i64 { return 42; }\n", encoding="ascii")
        (work / "bad.zcr").write_text("fn main() i64 { return missing; }\n", encoding="ascii")
        cc = logged_tool(work, "cc", compiler)
        az = logged_tool(work, "az", assembler)
        dist = [
            ("linux-base", hosts[0], []),
            ("linux-opt", hosts[0], ["--opt"]),
            ("linux-auto", hosts[0], ["--stack=auto"]),
            ("linux-guard", hosts[0], ["--opt", "--safe", "--stack-guard", "--stack=auto"]),
            ("mac-arm-base", hosts[1], []),
            ("mac-arm-opt", hosts[1], ["--opt"]),
            ("mac-arm-guard", hosts[1], ["--opt", "--safe", "--stack-guard", "--stack=auto"]),
            ("mac-intel-cas", hosts[3], []),
            ("windows-coff", hosts[2], []),
            ("windows-coff-guard", hosts[2], ["--opt", "--safe", "--stack-guard", "--stack=3MiB"]),
        ]
        for outname, target, flags in dist:
            shared = target in modes
            out = work / outname
            args = [driver, cc, az, target]
            tf = "--target=" + target
            run(args + ["compute.zcr", outname, *flags], work)
            cc_log = json.loads((work / "cc.log").read_text().splitlines()[-1])
            as_log = json.loads((work / "az.log").read_text().splitlines()[-1])
            assert cc_log[3].startswith("--source-receipt-fd=") and cc_log[3][20:].isdigit(), cc_log
            assert cc_log[:3] + cc_log[4:] == ["compute.zcr", tf, "--source-cwd=" + str(work.resolve())] + (
                [modes[target]] if shared else []
            ) + flags, cc_log
            input_arg = "/dev/fd/0" if target == "macos-aarch64" else "--stdin"
            assert as_log[0] == input_arg and as_log[1:] == [tf], as_log
            assert not list(work.glob("*.mkexe.*")), "temporary files leaked"

            legacy = run([compiler, "compute.zcr", tf, *flags], work).stdout
            (work / "comparison.cas").write_bytes(legacy)
            assert out.read_bytes() == run([assembler, "comparison.cas", tf], work).stdout
            if (linux and target == hosts[0]) or (mac and target == hosts[1]):
                payload = run([str(out)], work, expected=42)
                assert not payload.stdout and not payload.stderr
            saved = out.read_bytes()
            stamp = (work / (outname + ".mkexe")).read_bytes()
            assert stamp[0] == 6
            unchanged = run(args + ["compute.zcr", outname, *flags], work)
            assert b"is up to date" in unchanged.stdout
            # Metadata-only artifacts from either old assembly path rebuild.
            stamp_path = work / (outname + ".mkexe")
            for old_schema in (3, 4, 5):
                stamp_path.write_bytes(bytes([old_schema]) + stamp[1:])
                updated = run(args + ["compute.zcr", outname, *flags], work)
                assert b"is up to date" not in updated.stdout
                stamp = stamp_path.read_bytes()
                assert stamp[0] == 6 and out.read_bytes() == saved
            failed = run(args + ["bad.zcr", outname, *flags], work, expected=1)
            assert b"undefined variable missing" in failed.stderr
            assert out.read_bytes() == saved and (work / (outname + ".mkexe")).read_bytes() == stamp
            assert not list(work.glob("*.mkexe.*")), "temporary files leaked on failure"
            print("native driver: " + outname + " parity + cache + error preservation")
        if not linux:
            print("ELF execution omitted: host is not Linux x86-64")
        if not mac:
            print("Mach-O ARM64 execution omitted: host is not macOS ARM64")


def check_external(driver, compiler, assembler):
    root = pathlib.Path(__file__).resolve().parents[1]
    cli = str(root / "bin/zincar")
    system, machine = platform.system(), platform.machine()
    host = {("Linux", "x86_64"): "linux-x86_64",
            ("Darwin", "arm64"): "macos-aarch64"}.get((system, machine))
    if not host:
        return
    with tempfile.TemporaryDirectory(prefix="zincar-module-cache-") as d:
        app = pathlib.Path(d).resolve() / "external app"
        app.mkdir()
        for name in ("rt", "lib"):
            (app / name).symlink_to(root / name, target_is_directory=True)
        (app / "zincar.pkg").write_text("entry = main.zcr\n", encoding="ascii")
        entry = app / "main.zcr"
        entry.write_text(
            'include "$RT";\ninclude "lib/sliceio.zcr";\n'
            'include "./counter.zcr";\n'
            f'include "{app}/counter.zcr";\n'
            'fn main() i64 { return value(); }\n',
            encoding="ascii")
        counter = app / "counter.zcr"
        plain = "fn value() i64 { return %d; }\n"
        counter.write_text(plain % 42, encoding="ascii")
        # Exercise the POSIX source fallback explicitly, even when this
        # checkout also has an installed standalone native driver.
        cli_env = {**os.environ, "ZINCAR_NO_NATIVE_DISPATCH": "1"}
        run([cli, "check", "--safe", "main.zcr"], app, env=cli_env)
        run([cli, "check", "--safe"], app, env=cli_env)
        run([cli, "build", "--safe", "-o", "manifest"], app, env=cli_env)
        run(["./manifest"], app, expected=42)
        args = [driver, compiler, assembler, host, "main.zcr", "app", "--safe"]
        run(args, app)
        run(["./app"], app, expected=42)
        out = app / "app"
        stamp = out.stat()
        assert b"is up to date" in run(args, app).stdout
        assert out.stat().st_mtime_ns == stamp.st_mtime_ns
        before = counter.stat()
        counter.write_text(plain % 44, encoding="ascii")
        os.utime(counter, ns=(before.st_atime_ns, before.st_mtime_ns))
        assert counter.stat().st_mtime_ns == before.st_mtime_ns
        assert b"is up to date" not in run(args, app).stdout
        run(["./app"], app, expected=44)
        assert b"is up to date" in run(args, app).stdout
        run([cli, "build", "--safe", "-o", "manifest"], app, env=cli_env)
        run(["./manifest"], app, expected=44)
        # A successful compiler can leave an absent or mismatched receipt.
        # The executable is still useful; the next build must not reuse it.
        wrapper = app / "compiler-wrapper"
        wrapper.write_text(f"""#!{sys.executable}
import os, pathlib, subprocess, sys
mode = os.environ["ZINCAR_TEST_RECEIPT"]
args = sys.argv[1:]
fd = None
for arg in args:
    if arg.startswith("--source-receipt-fd="):
        fd = int(arg.split("=", 1)[1])
        break

def run_child(child_args=args, pass_fd=None, wait=True):
    kwargs = {{}}
    if pass_fd is not None:
        kwargs["pass_fds"] = (pass_fd,)
    cmd = [{compiler!r}, *child_args]
    if wait:
        return subprocess.call(cmd, **kwargs)
    return subprocess.Popen(cmd, **kwargs)

if mode == "edit-restore":
    source = pathlib.Path("counter.zcr")
    stamp = source.stat()
    original = source.read_bytes()
    try:
        source.write_bytes(original.replace(b"return 44;", b"return 45;"))
        code = run_child(pass_fd=fd)
    finally:
        source.write_bytes(original)
        os.utime(source, ns=(stamp.st_atime_ns, stamp.st_mtime_ns))
elif mode == "missing":
    if fd is not None:
        os.close(fd)
        fd = None
    code = run_child()
elif mode in ("mismatched", "short") and fd is not None:
    read_fd, write_fd = os.pipe()
    child_args = ["--source-receipt-fd=" + str(write_fd) if a.startswith("--source-receipt-fd=") else a
                  for a in args]
    child = run_child(child_args, pass_fd=write_fd, wait=False)
    os.close(write_fd)
    chunks = []
    while True:
        chunk = os.read(read_fd, 65536)
        if not chunk:
            break
        chunks.append(chunk)
    os.close(read_fd)
    code = child.wait()
    if code == 0:
        data = b"".join(chunks)
        if mode == "short":
            data = data[:40 + 1024 + 32]
        else:
            data = data[:-1] + bytes([data[-1] ^ 1])
        view = memoryview(data)
        while view:
            written = os.write(fd, view)
            view = view[written:]
else:
    code = run_child(pass_fd=fd)
if fd is not None:
    try:
        os.close(fd)
    except OSError:
        pass
raise SystemExit(code)
""", encoding="utf-8")
        wrapper.chmod(0o755)
        wrapped = [driver, str(wrapper), assembler, host, "main.zcr", "uncached", "--safe"]
        for mode in ("missing", "mismatched", "short"):
            env = {**os.environ, "ZINCAR_TEST_RECEIPT": mode}
            for _ in range(2):
                proc = subprocess.run(wrapped, cwd=app, env=env, capture_output=True, check=True)
                assert b"is up to date" not in proc.stdout
                assert not (app / "uncached.mkexe").exists()
                assert not list(app.glob("*.mkexe.*"))
                run(["./uncached"], app, expected=44)
        # Deterministically simulate a normal edit followed by undo while
        # the build runs. The compiler must see the temporary file bytes.
        env = {**os.environ, "ZINCAR_TEST_RECEIPT": "edit-restore"}
        subprocess.run(wrapped, cwd=app, env=env, capture_output=True, check=True)
        run(["./uncached"], app, expected=45)
        assert not (app / "uncached.mkexe").exists()
        assert not list(app.glob("*.mkexe.*"))
        env["ZINCAR_TEST_RECEIPT"] = "normal"
        restored = subprocess.run(wrapped, cwd=app, env=env, capture_output=True, check=True)
        assert b"is up to date" not in restored.stdout
        run(["./uncached"], app, expected=44)
        stable = subprocess.run(wrapped, cwd=app, env=env, capture_output=True, check=True)
        assert b"is up to date" in stable.stdout
        # Check both safety choices and their distinct cache entries.
        (app / "legacy.zcr").write_text(
            "fn main() i64 { let storage = alloc(8); return 42; }\n", encoding="ascii")
        (app / "ordinary.zcr").write_text("fn main() i64 { return 42; }\n", encoding="ascii")
        for flags in ([], ["--opt"]):
            run([cli, "check", "legacy.zcr", "--raw", *flags], app, env=cli_env)
            for mode in ([], ["--safe"]):
                bad = run([cli, "check", "legacy.zcr", *mode, *flags], app, expected=1, env=cli_env)
                assert b"requires an unsafe context" in bad.stderr
        (app / "explicit.zcr").write_text(
            "fn main() i64 { unsafe { let storage = alloc(8); } return 42; }\n",
            encoding="ascii")
        run([cli, "check", "explicit.zcr", "--safe", "--opt"], app, env=cli_env)
        build = [cli, "build", "legacy.zcr", "-o", "legacy"]
        image, receipt = app / "legacy", app / "legacy.mkexe"

        def identity(path):
            st = path.stat()
            return st.st_ino, st.st_mtime_ns

        run([*build, "--raw"], app, env=cli_env)
        before = identity(image)
        run([*build, "--raw"], app, env=cli_env)
        assert identity(image) == before
        saved = (image.read_bytes(), receipt.read_bytes())
        for mode in ([], ["--safe"]):
            bad = run([*build, *mode], app, expected=1, env=cli_env)
            assert b"requires an unsafe context" in bad.stderr
            assert (image.read_bytes(), receipt.read_bytes()) == saved
        run(["./legacy"], app, expected=42)
        run([*build, "--raw", "--opt"], app, env=cli_env)
        before = identity(image)
        run([*build, "--raw", "--opt"], app, env=cli_env)
        assert identity(image) == before

        ordinary = [cli, "build", "ordinary.zcr", "-o", "ordinary"]
        image = app / "ordinary"
        run(ordinary, app, env=cli_env)
        for mode, hit in (("--safe", True), ("--raw", False), ("--raw", True), ("--safe", False)):
            before = identity(image)
            run([*ordinary, mode], app, env=cli_env)
            assert (identity(image) == before) == hit, mode
        print("public safety modes: checked rejection, checked/default receipt parity and raw cache separation")

        # "$RT" must not match a filename by substring.
        (app / "x$RTy").write_text("fn helper() i64 { return 40; }\n", encoding="ascii")
        entry.write_text('include "x$RTy";\nfn main() i64 { return helper(); }\n', encoding="ascii")
        run(args, app)
        assert b"is up to date" in run(args, app).stdout
        run(["./app"], app, expected=40)
        print("external modules: absolute/relative aliases + $RT + content refresh")


def check_standard(compiler):
    root = pathlib.Path(__file__).resolve().parents[1]
    cli = str(root / "bin/zincar")
    cli_env = {**os.environ, "ZINCAR_NO_NATIVE_DISPATCH": "1"}
    if (platform.system(), platform.machine()) not in (("Linux", "x86_64"), ("Darwin", "arm64")):
        return
    with tempfile.TemporaryDirectory(prefix="zincar logical std ! ") as raw:
        app = pathlib.Path(raw).resolve()
        entry = app / "main.zcr"
        entry.write_text(
            'use std.option;\n'
            'use std.option\n'
            'use std.result\n'
            'fn main() i64 { return option::get_or(option::some(42), 0); }\n',
            encoding="ascii")
        for _ in range(2):
            run([cli, "build", "main.zcr", "-o", "app", "--safe"], app, env=cli_env)
            run(["./app"], app, expected=42)
            assert not (app / "app.mkexe").exists()
            assert not list(app.glob("app.mkexe.*"))
        missing = run([compiler, "main.zcr"], app, expected=1)
        assert b"configured absolute --stdlib-root" in missing.stderr
        entry.write_text(
            'use std.option\n'
            'fn main() i64 { let a: option::Option<i64> = option::Option<i64>.Some(42); '
            'match (a) { case Some(v) { return v; } case None() { return 0; } } }\n', encoding="ascii")
        kit = app / "relocated toolchain !"
        kit.mkdir()
        option = kit / "option.zcr"
        option.write_text("module option;\npub enum Option<T> { Some(T), None }\n", encoding="ascii")
        run([compiler, "main.zcr", "--stdlib-root=" + str(kit), "--emit=ir"], app)
        option.write_text("module option;\npub enum Option<T> { Other(T), None }\n", encoding="ascii")
        malformed = run([compiler, "main.zcr", "--stdlib-root=" + str(kit), "--emit=ir"], app, expected=1)
        assert b"invalid standard carrier declaration" in malformed.stderr
        (app / "lookalike.zcr").write_bytes(option.read_bytes())
        entry.write_text('use option\nfn main() i64 { return 42; }\n', encoding="ascii")
        run([compiler, "main.zcr", "--emit=ir", "--module-source=lookalike.zcr"], app)
        entry.write_text('import "lookalike.zcr";\nfn main() i64 { return 42; }\n', encoding="ascii")
        failed = run([compiler, "main.zcr"], app, expected=1)
        assert b"legacy import directive" in failed.stderr and b"include" in failed.stderr and b"use" in failed.stderr
        entry.write_text('import "std:option";\nfn main() i64 { return 42; }\n', encoding="ascii")
        failed = run([compiler, "main.zcr"], app, expected=1)
        assert b"legacy import directive" in failed.stderr and b"include" in failed.stderr and b"use" in failed.stderr
        entry.write_text('include "std:option";\nfn main() i64 { return 42; }\n', encoding="ascii")
        failed = run([compiler, "main.zcr"], app, expected=1)
        assert b"cannot read file" in failed.stderr
        entry.write_bytes((root / "tests/fixtures/stdio-first.zcr").read_bytes())
        for flags in ([], ["--opt"]):
            run([cli, "build", "main.zcr", "-o", "app", "--safe", *flags], app)
            for data in (b"", b"input", b"a\x00b"):
                io = subprocess.run(["./app"], cwd=app, input=data, capture_output=True, timeout=15)
                expected = data + b"|ok\n\n" + "\u8bcd😀\n\n\u8bcd😀\n\n".encode()
                assert (io.returncode, io.stdout, io.stderr) == (0, expected, b"note\n"), io
        print("logical std.io: checked stdin/stdout/stderr, empty/binary input and optimized build")
        print("logical standard modules: reserved identity, repeated selection, relocated root and cache bypass")


def warm_benchmark(old, driver, compiler, assembler):
    """Run manually; CI asserts hits, not machine-sensitive timing thresholds."""
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise ValueError("benchmark uses the native Linux x86-64 route")
    with tempfile.TemporaryDirectory(prefix="zincar-warm-") as d:
        work = pathlib.Path(d)
        for kib in (1, 64, 256):
            files = [f"part{i}.zcr" for i in range(8)]
            (work / "root.zcr").write_text(
                "".join(f'include "{f}";\n' for f in files) +
                "fn main() i64 { return value0(); }\n", encoding="ascii")
            for i, name in enumerate(files):
                block = "// " + ("x" * 56) + "\n"
                data = block * ((kib * 1024) // (len(files) * len(block)))
                (work / name).write_text(data + f"fn value{i}() i64 {{ return 42; }}\n",
                                         encoding="ascii")
            cases = [[exe, compiler, assembler, "linux-x86_64", "root.zcr", out]
                     for exe, out in ((old, "old"), (driver, "new"))]
            times = [[], []]
            for cmd in cases:
                run(cmd, work)
            for _ in range(32):
                for cmd, result in zip(cases, times):
                    start = perf_counter_ns()
                    p = run(cmd, work)
                    elapsed = perf_counter_ns() - start
                    assert b"is up to date" in p.stdout
                    result.append(elapsed / 1e6)
            print(f"{kib} KiB/9 files warm median (ms): "
                  f"baseline {median(times[0]):.3f}, patch {median(times[1]):.3f}")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    real = lambda v: str(pathlib.Path(v).resolve())
    p.add_argument("driver", type=real)
    p.add_argument("compiler", type=real)
    p.add_argument("assembler", type=real)
    p.add_argument("--compare-driver", type=real)
    p.add_argument("--external-only", action="store_true", help="run the native external-project smoke only")
    a = p.parse_args()
    if not a.external_only:
        check(a.driver, a.compiler, a.assembler)
    check_external(a.driver, a.compiler, a.assembler)
    check_standard(a.compiler)
    if a.compare_driver:
        warm_benchmark(a.compare_driver, a.driver, a.compiler, a.assembler)
