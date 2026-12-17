"""Acceptance of the opt-in ARM64 portable command, not a source install."""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import struct
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SCRATCH = runpy.run_path(str(ROOT / "tools/bootstrap_scratch.py"))["bootstrap_scratch"]


def run(argv, **kwargs):
    return subprocess.run(argv, capture_output=True, timeout=900, **kwargs)


def checked(argv, **kwargs):
    p = run(argv, **kwargs)
    assert p.returncode == 0, p
    return p


def machine(exe):
    data = exe.read_bytes()
    pe, = struct.unpack_from("<I", data, 60)
    assert data[:2] == b"MZ" and data[pe:pe + 4] == b"PE\0\0"
    return struct.unpack_from("<H", data, pe + 4)[0]


def prepare(compiler):
    compiler.parent.mkdir(parents=True, exist_ok=True)
    checked([sys.executable, "-B", ROOT / "bin/zincar", "build", "compiler/main.zcr",
             "--target=windows-x86_64", "--stack=compiler", "-o", compiler], cwd=ROOT)
    assert machine(compiler) == 0x8664
    print("Portable prerequisite: cross-built the real Zincar Windows x64 compiler")


def snapshot(root):
    return {p.relative_to(root).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest()
            if p.is_file() else None for p in root.rglob("*")}


def exercise(compiler):
    runpy.run_path(str(ROOT / "tests/python_windows_arm64.py"))["assert_native_windows"]()
    assert machine(compiler) == 0x8664
    clang = Path(os.environ["ZINCAR_WINDOWS_ARM64_CLANG"])
    assert machine(clang) == 0xaa64
    with SCRATCH(prefix="Zincar ARM64 kit ! ") as tmp:
        scratch = Path(tmp)
        kit = scratch / "tool kit"
        work = scratch / "external script ! work"
        (kit / "bin").mkdir(parents=True)
        work.mkdir()
        for name in ("lib", "rt"):
            shutil.copytree(ROOT / name, kit / name)
        shutil.copyfile(ROOT / "cc/back/windows_aarch64_runtime.s", kit / "rt/windows_aarch64_runtime.s")
        cmd_text = (ROOT / "tools/windows-arm64-kit/zincar.cmd").read_text(encoding="ascii")
        (kit / "bin/zincar.cmd").write_bytes(cmd_text.replace("\n", "\r\n").encode("ascii"))
        shutil.copyfile(compiler, kit / "bin/zincar1-x64.exe")
        runner = kit / "bin/zincar-jit-arm64.exe"
        checked([clang, "--target=aarch64-pc-windows-msvc", "-fuse-ld=lld",
                 "-O2", "-Wall", "-Wextra", "-Werror", "-DZINCAR_ARM64_JIT_PORTABLE",
                 "-Xlinker", "/entry:wmainCRTStartup", ROOT / "tools/jit_windows.c",
                 "-o", runner], cwd=ROOT)
        assert machine(runner) == 0xaa64
        shutil.copyfile(ROOT / "tests/fixtures/windows-arm64-aot.zcr", work / "formal.zcr")
        (work / "filter.zcr").write_text(
            'fn main() i64 { unsafe { let b = alloc(64); while (true) { '
            'let n = sys_read(0, b, 64); if (n < 0) { return 5; } '
            'if (n == 0) { return 0; } if (sys_write(1, b, n) != n) { return 6; } '
            '} } return 7; }\n', encoding="ascii")
        (work / "fault.zcr").write_text('fn main() i64 { unsafe { return get64(0); } }\n', encoding="ascii")
        (work / "bad.zcr").write_text('fn main() i64 { return missing; }\n', encoding="ascii")
        cli = kit / "bin/zincar.cmd"
        sys32 = Path(os.environ["SystemRoot"]) / "System32"
        cmd = sys32 / "cmd.exe"
        who = checked([sys32 / "whoami.exe", "/user", "/fo", "csv", "/nh"]).stdout
        sid = who.rstrip().rsplit(b',', 1)[1].strip(b'"').decode("ascii")
        env = {**os.environ, "PATH": str(sys32), "TEMP": str(scratch / "missing"),
               "TMP": str(scratch / "missing"), "TMPDIR": str(scratch / "missing")}

        def user(*args, data=b"", timing=False):
            quoted = " ".join('"' + str(a) + '"' for a in (cli, "run", *args))
            return run(f'"{cmd}" /d /v:off /s /c "{quoted}"', executable=cmd, cwd=work,
                       env={**env, **({"ZINCAR_ARM64_TIMING": "1"} if timing else {})}, input=data)

        before = snapshot(scratch)
        # Inherited explicit deny for files/directories created by toolchain.
        # Existing fixtures and tool files are readable; remove only our new
        # deny ACE before test scripts intentionally write output.
        locked = []
        try:
            for directory in (kit, work):
                checked([sys32 / "icacls.exe", directory, "/deny",
                         f"*{sid}:(OI)(CI)(WD,AD,WEA,WA,DC,DE)"])
                locked.append(directory)
            for path in (work / "acl-probe", work / "filter.zcr", kit / "acl-probe",
                         kit / "bin/zincar.cmd"):
                try:
                    with path.open("ab"):
                        pass
                except PermissionError:
                    continue
                raise AssertionError(f"write-denial fixture did not deny a write: {path}")
            payload = bytes(range(256)) * 20
            for opts in ((), ("--safe", "--opt")):
                p = user("filter.zcr", *opts, data=payload)
                assert (p.returncode, p.stdout, p.stderr) == (0, payload, b""), p
            p = user("filter.zcr", data=b"", timing=True)
            assert p.returncode == 0 and not p.stdout, p
            for phase in (b"x64 compiler", b"runtime assembly tail", b"memory link"):
                assert b"arm64-jit " + phase in p.stderr, p.stderr
            print(p.stderr.decode("ascii"), end="")
            p = user("fault.zcr")
            assert p.returncode == 139, p
            p = user("bad.zcr")
            assert p.returncode == 1 and b"undefined variable missing" in p.stderr, p
            p = user("filter.zcr", "--native")
            assert p.returncode == 2 and b"no disk fallback" in p.stderr, p
            assert before == snapshot(scratch), "run wrote a file"
        finally:
            for directory in reversed(locked):
                checked([sys32 / "icacls.exe", directory, "/remove:d", f"*{sid}"])
        path, append = work / "数据.txt", work / "追加.txt"
        for flags in (("--safe",), ("--safe", "--opt")):
            p = user("formal.zcr", *flags, "--", "", "测试", path, append)
            assert (p.returncode, p.stdout, p.stderr) == (42, b"firstsecond", b"arm64 ready"), p
        assert path.read_bytes() == b"firstsecond"
        assert append.read_bytes() == b"appendappend"
    print("Windows ARM64 portable run PASS: live x64 Zincar under emulation; native ARM64 execution, denied tool writes")


def source_native():
    # Keep this explicit lab entry point separate from host_target() and the
    # public installer. ARM64 Python reconstructs the existing Windows x64
    # ladder, whose .exe stages run under Windows' x64 emulation.
    runpy.run_path(str(ROOT / "tests/python_windows_arm64.py"))["assert_native_windows"]()
    bootstrap = runpy.run_path(str(ROOT / "tools/bootstrap.py"))
    with SCRATCH(prefix="Zincar ARM64 local compiler ") as tmp:
        stage = Path(tmp)
        assert bootstrap["windows_bootstrap"](False, source_root=ROOT, result=stage) == 0
        compiler, assembler = stage / "compiler", stage / "assembler"
        assert machine(compiler) == machine(assembler) == 0x8664
        compiler = compiler.rename(stage / "zincar1-x64.exe")
        print("Private Windows x64 compiler reconstructed from the checkout on this ARM64 worker")
        exercise(compiler)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("cross-build", "native", "source-native"))
    parser.add_argument("compiler", type=Path, nargs="?")
    args = parser.parse_args()
    if args.mode == "source-native":
        if args.compiler:
            parser.error("source-native reconstructs its own compiler privately")
        source_native()
    else:
        if args.compiler is None:
            parser.error(args.mode + " requires a compiler path")
        (prepare if args.mode == "cross-build" else exercise)(args.compiler.resolve())


if __name__ == "__main__":
    main()
