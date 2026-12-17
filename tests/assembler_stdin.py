"""Compare the native x86 assembler's file and stdin modes without executing target code."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
LIMIT = 4 * 1024 * 1024


def exercise(assembler, *, cwd=ROOT, env=None):
    fixture = ROOT / "asm0/hello.cas"
    for target in ("linux-x86_64", "macos-x86_64"):
        args = [assembler, "--target=" + target]
        raw = subprocess.run([*args, str(fixture)], cwd=cwd, env=env, capture_output=True, timeout=30)
        piped = subprocess.run([*args, "--stdin"], input=fixture.read_bytes(),
                               cwd=cwd, env=env, capture_output=True, timeout=30)
        assert raw.returncode == 0 and raw.stdout, (target, raw)
        assert (piped.returncode, piped.stdout, piped.stderr) == (raw.returncode, raw.stdout, raw.stderr), (target, piped, raw)
    pe = subprocess.run([assembler, "--target=windows-x86_64", "--stdin"],
                        input=b".import KERNEL32.dll ExitProcess\n_start:\n    sub rsp, 40\n    mov ecx, 42\n    callimp ExitProcess\n",
                        cwd=cwd, env=env, capture_output=True, timeout=30)
    assert pe.returncode == 0 and not pe.stderr and pe.stdout.startswith(b"MZ"), pe
    large = subprocess.run([assembler, "--target=linux-x86_64", "--stdin"],
                           input=b" " * (LIMIT + 1), cwd=cwd, env=env, capture_output=True, timeout=30)
    assert large.returncode == 1 and not large.stdout and b"4 MiB" in large.stderr, large
    arm = subprocess.run([assembler, "--target=macos-aarch64", "--stdin"],
                         input=b"", cwd=cwd, env=env, capture_output=True, timeout=30)
    assert arm.returncode == 2 and not arm.stdout and b"x86-64" in arm.stderr, arm
    print("ASSEMBLER STDIN PASS: x86 file parity, PE stream, capacity and target checks")


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("usage: tests/assembler_stdin.py PATH_TO_ASSEMBLER")
    exercise(str(Path(sys.argv[1]).resolve()))
