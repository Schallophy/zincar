"""C ABI string literal regression: compare final linked bytes, not assembly text.

Covers non-ASCII bytes followed by 0-9, a-f, A-F, quote/backslash characters, and the
terminating NUL. The fixture calls a C callback for every byte including the trailing NUL.
Run natively on Linux x86-64, macOS arm64/x86-64 and Windows x64 (see CI steps).
"""
import os, platform, shutil, subprocess, sys, tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests/fixtures/c-abi"

def invoke(args, cwd=None, env=None, timeout=120):
    p = subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=timeout)
    if p.returncode != 0:
        raise AssertionError((args, p.returncode, p.stdout[-500:], p.stderr[-2000:]))
    return p.stdout

def find_clang():
    exe = os.environ.get("CLANG") or shutil.which("clang") or shutil.which("clang.exe")
    if exe:
        return exe
    if sys.platform == "win32":
        cand = Path(os.environ["ProgramFiles"]) / "LLVM" / "bin" / "clang.exe"
        if cand.exists():
            return str(cand)
    raise RuntimeError("clang not found (set CLANG)")

def host_target():
    system = platform.system()
    machine = platform.machine().lower()
    if system == "Darwin" and machine == "arm64":
        return "macos-aarch64", ["-target", "arm64-apple-macos14"]
    if system == "Darwin" and machine == "x86_64":
        return "macos-x86_64", ["-target", "x86_64-apple-macos14"]
    if system == "Linux" and machine in ("x86_64", "amd64"):
        return "linux-x86_64", []
    if system == "Windows" and machine in ("amd64", "x86_64"):
        return "windows-x86_64", ["--target=x86_64-pc-windows-msvc"]
    raise RuntimeError(f"unsupported host for C ABI strings test: {system}/{machine}")

def verify(repo, work, emit_cmd, target, clang, clang_target=None,
           cwd=None, env=None, fixtures=FIXTURES, exe_suffix=None):
    """Build strings fixture with native+llvm and both opt levels; compare linked bytes."""
    repo = Path(repo)
    work = Path(work)
    work.mkdir(parents=True, exist_ok=True)
    clang_target = list(clang_target or [])
    zsrc = Path(fixtures) / "strings.zcr"
    csrc = Path(fixtures) / "strings.c"
    host_o = work / "strings_host.o"
    invoke([clang, *clang_target, "-O2", "-c", str(csrc), "-o", str(host_o)], cwd=work, env=env)
    if exe_suffix is None:
        exe_suffix = ".exe" if target == "windows-x86_64" else ""
    passed = 0
    for backend in ("native", "llvm"):
        for opt in (False, True):
            tag = f"{backend}_{'opt' if opt else 'plain'}"
            src = work / (tag + (".s" if backend == "native" else ".ll"))
            obj = work / (tag + ".obj")
            exe = work / (tag + exe_suffix)
            emit_args = [str(x) for x in emit_cmd] + [str(zsrc), "--target=" + target,
                                                       "--backend=" + backend, "--safe"]
            if opt:
                emit_args.append("--opt")
            emitted = invoke(emit_args, cwd=cwd or repo, env=env)
            if not emitted.strip():
                raise AssertionError((emit_args, "empty emission"))
            src.write_bytes(emitted)
            level = "-O2" if opt else "-O0"
            if backend == "native" and target == "linux-x86_64" and sys.platform.startswith("linux") and shutil.which("as"):
                # Exercise GNU as (the third assembler family) on its native Linux CI host.
                invoke(["as", "--64", str(src), "-o", str(obj)], cwd=work, env=env)
            else:
                # clang integrated assembler consumes the emitted native assembly / LLVM IR
                invoke([clang, *clang_target, level, "-c", str(src), "-o", str(obj)], cwd=work, env=env)
            link = [clang, *clang_target]
            if target == "windows-x86_64":
                link.append("-fuse-ld=lld")
            link += [str(host_o), str(obj), "-o", str(exe)]
            invoke(link, cwd=work, env=env)
            p = subprocess.run([str(exe)], cwd=work, env=env, capture_output=True, timeout=30)
            if p.returncode != 0:
                raise AssertionError((tag, target, "final bytes mismatch",
                                      p.stdout[-1000:], p.stderr[-1000:], src))
            passed += 1
    print(f"C ABI strings {target}: {passed} cases PASS (native/llvm x plain/opt, final bytes)", flush=True)
    return passed

def main(argv):
    target, clang_target = host_target()
    if len(argv) == 2 and argv[0] == "--target":
        target = argv[1]
        clang_target = {
            "macos-aarch64": ["-target", "arm64-apple-macos14"],
            "linux-x86_64": [],
            "windows-x86_64": ["--target=x86_64-pc-windows-msvc"],
        }[target]
    elif len(argv) != 0:
        sys.stderr.write("usage: c_abi_strings.py [--target linux-x86_64|macos-aarch64|macos-x86_64|windows-x86_64]\n")
        return 2
    clang = find_clang()
    if sys.platform == "win32" and cwd_driver_needs_cmd():
        cmd = [os.environ.get("COMSPEC", "cmd.exe"), "/d", "/v:off", "/c", r"bin\zincar.cmd", "emit-c-abi"]
    else:
        cmd = [str(ROOT / "bin/zincar"), "emit-c-abi"]
    with tempfile.TemporaryDirectory(prefix="zincar-c-abi-strings-") as d:
        verify(ROOT, Path(d), cmd, target, clang, clang_target, cwd=ROOT)
    return 0

def cwd_driver_needs_cmd():
    return (ROOT / "bin/zincar.cmd").exists() and not (ROOT / ".build/zincar1").exists()

if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
