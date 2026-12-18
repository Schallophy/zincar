"""Cross-build with Zincar's live source compiler, then run on Windows ARM64."""
import argparse
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from python_windows_arm64 import check_pe

ROOT = Path(__file__).resolve().parents[1]
TARGET = "--target=windows-aarch64"
SOURCE = ROOT / "tests/fixtures/windows-arm64-aot.zcr"


def run(argv):
    return subprocess.run(argv, cwd=ROOT, capture_output=True, timeout=900)


def build(out):
    out.mkdir(parents=True, exist_ok=True)
    driver = [sys.executable, "-B", ROOT / "bin/zincar"]
    for name, opts in [("plain", []), ("opt", ["--opt"])]:
        path = out / (name + ".exe")
        prefix = [*driver, "build", SOURCE, TARGET, "--safe", *opts, "-o"]
        compiled = run([*prefix, path])
        assert compiled.returncode == 0, compiled
        check_pe(path.read_bytes(), True)
        stdout = run([*prefix, "-"])
        assert stdout.returncode == 0 and stdout.stdout == path.read_bytes(), stdout.stderr
    asm = run([*driver, "emit-coff-asm", SOURCE, TARGET, "--safe"])
    assert asm.returncode == 0 and not asm.stderr, asm.stderr
    for pattern in (b".seh_proc ", b"bl zcr_stack_probe", b".equ ZCR_AOT, 1",
                    b"adrp x9, .g2147483647", b"bl zcr_windows_mem_alloc",
                    b"bl zcr_windows_stat", b"bl zcr_windows_unlink"):
        assert pattern in asm.stdout, pattern
    with tempfile.TemporaryDirectory() as tmp:
        fail = Path(tmp) / "unsupported.zcr"
        fail.write_text("fn main() i64 { unsafe { return sys_getpid(); } }\n", encoding="ascii")
        expect = run([*driver, "build", fail, TARGET, "-o", out / "rejected.exe"])
        assert expect.returncode == 1 and b"does not support syscall getpid" in expect.stderr, expect
        assert not (out / "rejected.exe").exists()
    print("Windows ARM64 AOT: live host compiler produced plain and optimized PE32+; cross only")


def native(artifacts):
    assert platform.system() == "Windows" and platform.machine().lower() in ("arm64", "aarch64")
    check_pe(Path(sys.executable).read_bytes())  # No emulated test process.
    with tempfile.TemporaryDirectory(prefix="Windows ARM64 AOT ") as tmp:
        for name in ("plain", "opt"):
            exe = artifacts / (name + ".exe")
            check_pe(exe.read_bytes(), True)
            path = Path(tmp) / (name + " 文档.txt")
            append = Path(tmp) / (name + " 追加.txt")
            scratch = Path(tmp) / (name + " 删除.txt")
            failures = {68: "create", 69: "append open", 73: "first write",
                        74: "first close", 75: "second write", 76: "second close",
                        77: "append-only path", 78: "stat kind or size",
                        79: "stat timestamp", 80: "file removal",
                        81: "missing file metadata/removal"}
            for pass_no in range(2):  # missing paths, then existing paths
                result = run([exe, "", "测试", path, append, scratch])
                assert (result.returncode, result.stdout, result.stderr) == (
                    42, b"firstsecond", b"arm64 ready"), (failures.get(result.returncode), result)
                assert path.read_bytes() == b"firstsecond"  # each creation truncates
                assert append.read_bytes() == b"append" * (pass_no + 1)  # each write appends
                assert not scratch.exists()
    print("Windows ARM64 AOT native PASS: both outputs ran with stdout/stderr, UTF-8 argv and files")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("build", "native"))
    parser.add_argument("artifacts", type=Path)
    args = parser.parse_args()
    if args.mode == "build":
        build(args.artifacts.resolve())
    else:
        native(args.artifacts.resolve())


if __name__ == "__main__":
    main()
