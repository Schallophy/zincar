"""Exercise the native assembler's growable file, companion and stdin inputs."""
import json
import platform
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
PAST_OLD_LIMIT = 4 * 1024 * 1024 + 1
PE = b".import KERNEL32.dll ExitProcess\n.import KERNEL32.dll GetCurrentProcessId\n_start:\n    sub rsp, 40\n    mov ecx, 42\n    callimp ExitProcess\n"


def exercise(assembler, *, cwd=ROOT, env=None):
    fixture = ROOT / "asm0/hello.cas"

    def run(*args, data=None):
        return subprocess.run([assembler, *args], input=data, cwd=cwd, env=env,
                              capture_output=True, timeout=30)

    for target in ("linux-x86_64", "macos-x86_64"):
        flag = "--target=" + target
        raw = run(flag, fixture)
        piped = run(flag, "--stdin", data=fixture.read_bytes())
        assert raw.returncode == 0 and raw.stdout, (target, raw)
        assert (piped.returncode, piped.stdout, piped.stderr) == (raw.returncode, raw.stdout, raw.stderr), (target, piped, raw)
    pe_flag = "--target=windows-x86_64"
    pe = run(pe_flag, "--stdin", data=PE)
    assert pe.returncode == 0 and not pe.stderr and pe.stdout.startswith(b"MZ"), pe
    row = b" " * 127 + b"\n"
    big = PE + row * (PAST_OLD_LIMIT // len(row) + 1)
    grown_pipe = run(pe_flag, "--stdin", data=big)
    assert (grown_pipe.returncode, grown_pipe.stdout, grown_pipe.stderr) == (0, pe.stdout, b""), grown_pipe
    # Last file byte exactly fills the first mapping's payload; EOF must
    # remain valid with its retained trailing NUL.
    boundary = PE + b" " * (65535 - len(PE))
    exact_pipe = run(pe_flag, "--stdin", data=boundary)
    assert (exact_pipe.returncode, exact_pipe.stdout, exact_pipe.stderr) == (0, pe.stdout, b""), exact_pipe
    with TemporaryDirectory(prefix="zincar-assembler-input-") as tmp:
        work = Path(tmp)
        big_file = work / "large source.s"
        big_file.write_bytes(big)
        raw = run(pe_flag, big_file)
        assert (raw.returncode, raw.stdout, raw.stderr) == (0, pe.stdout, b""), raw
        reported = run(pe_flag, big_file, "--capacity-report")
        rows = reported.stdout.splitlines()
        assert reported.returncode == 0 and not reported.stderr, reported
        assert f"input_bytes {len(big)} -".encode() in rows, rows
        # The count compares borrowed import names; it must precede unmapping.
        assert any(row.startswith(b"import_directives 2 ") for row in rows), rows
        assert any(row.startswith(b"dll_groups 1 ") for row in rows), rows

        primary = work / "primary.s"
        primary.write_bytes(b"_start:\n    mov eax, 60\n    xor edi, edi\n    syscall\n")
        part = work / "companion source.s"
        companion = b"\ncompanion_marker:\n    ret\n"
        part.write_bytes(companion)
        base = run("--target=linux-x86_64", primary, "--source=" + str(part))
        assert base.returncode == 0 and not base.stderr, base
        part.write_bytes(row * (PAST_OLD_LIMIT // len(row) + 1) + companion)
        grown = run("--target=linux-x86_64", primary, "--source=" + str(part))
        assert (grown.returncode, grown.stdout, grown.stderr) == (0, base.stdout, b""), grown
        arm_src = (
            b".text\n.globl _start\n_start:\n"
            b"    adrp x1, .g0\n    add x1, x1, :lo12:.g0\n"
            b"    ldrb w0, [x1]\n    add w0, w0, #1\n    strb w0, [x1]\n"
            b"    adrp x1, .str0\n    add x1, x1, :lo12:.str0\n"
            b"    ldrb w1, [x1]\n    add w0, w0, w1\n    ret\n"
            b".data\n.g0:\n    .ascii \"!\"\n.str0:\n    .ascii \"\\x08\"\n"
        )
        arm_part = b".text\ncompanion_marker:\n    ret\n"
        primary.write_bytes(arm_src)
        part.write_bytes(arm_part)
        padding = row * (PAST_OLD_LIMIT // len(row) + 1)
        for arm_target in ("macos-aarch64", "linux-aarch64"):
            flag = "--target=" + arm_target
            companion_arg = "--source=" + str(part)
            small = run(flag, primary, companion_arg)
            assert small.returncode == 0 and small.stdout and not small.stderr, small
            big_file.write_bytes(arm_src + padding)
            large = run(flag, big_file, companion_arg)
            want = (0, small.stdout, b"")
            assert (large.returncode, large.stdout, large.stderr) == want, large
            if arm_target == "macos-aarch64" and sys.platform == "darwin" and platform.machine() == "arm64":
                image = work / "large-arm64-macho"
                image.write_bytes(large.stdout)
                image.chmod(0o755)
                proc = subprocess.run([image], cwd=cwd, env=env, capture_output=True, timeout=10)
                assert (proc.returncode, proc.stdout, proc.stderr) == (42, b"", b""), proc
            part.write_bytes(padding + arm_part)
            linked = run(flag, primary, companion_arg)
            assert (linked.returncode, linked.stdout, linked.stderr) == want, linked
            part.write_bytes(arm_part)
            reported = run(flag, big_file, companion_arg, "--capacity-report")
            size = len(arm_src) + len(padding) + 1 + len(arm_part)
            assert reported.returncode == 0 and not reported.stderr, reported
            assert f"input_bytes {size} -".encode() in reported.stdout.splitlines()
            if arm_target == "linux-aarch64":
                streamed = run(flag, "--stdin", companion_arg, data=arm_src + padding)
                assert (streamed.returncode, streamed.stdout, streamed.stderr) == want, streamed
        missing = work / "missing.s"
        bad_source = run(missing)
        assert (bad_source.returncode, bad_source.stdout) == (1, b"") and b"cannot read file" in bad_source.stderr
        bad_part = run(fixture, "--source=" + str(missing))
        assert (bad_part.returncode, bad_part.stdout) == (1, b"") and b"cannot read companion assembly" in bad_part.stderr

    arm = run("--target=macos-aarch64", "--stdin", data=b"")
    assert arm.returncode == 2 and not arm.stdout and b"x86-64" in arm.stderr, arm
    print("ASSEMBLER STDIN PASS: x86 and ARM64 file/stdin/companion growth, PE parity and error boundaries")


def exercise_memory(compiler, target, *, cwd=ROOT, env=None):
    fixture = ROOT / "tests/fixtures/assembler-input.zcr"
    cmd = [compiler, fixture.as_posix(), "--emit=ir", "--target=" + target]
    for flags in ((), ("--opt",)):
        ir = subprocess.run([*cmd, *flags], cwd=cwd, env=env, capture_output=True, timeout=30)
        assert ir.returncode == 0 and ir.stdout and not ir.stderr, ir
        tracer = [sys.executable, "-I", "-B", ROOT / "ir/test_memory_events.py"]
        for status, opts, events in (
            (0, [], [["alloc", 65536], ["alloc", 131072], ["free", 65536], ["free", 131072]]),
            (11, ["--oom-size", "65536"], [["oom", 65536]]),
            (12, ["--oom-size", "131072"], [["alloc", 65536], ["oom", 131072], ["free", 65536]]),
        ):
            result = subprocess.run([*tracer, "--want", str(status), *opts],
                                    input=ir.stdout, cwd=cwd, env=env,
                                    capture_output=True, timeout=30)
            assert result.returncode == 0 and not result.stderr, result
            assert json.loads(result.stdout) == events, result
    print("ASSEMBLER INPUT IR PASS: overflow, failure atomicity and cleanup, default/opt")


if __name__ == "__main__":
    if len(sys.argv) not in (2, 4):
        sys.exit("usage: tests/assembler_stdin.py ASSEMBLER [COMPILER TARGET]")
    exercise(str(Path(sys.argv[1]).resolve()))
    if len(sys.argv) == 4:
        exercise_memory(str(Path(sys.argv[2]).resolve()), sys.argv[3])
