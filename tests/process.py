"""Run direct subprocesses through native and actual IR, not a shell."""
import json
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"
PARENT_ONLY = "ZCR_TEST_PARENT_ENV"
CHILD = r'''
import os, signal, sys
mode = sys.argv[1]
if mode == "exit":
    sys.exit(int(sys.argv[2]))
if mode == "signal":
    os.kill(os.getpid(), signal.SIGTERM)
    sys.exit(89)

assert sys.argv[2:] == ["", "two words", ";literal", "$(literal)", "'\"\\", "\u96ea"], sys.argv
assert os.environ["ZCR_CHILD"] == "x=y"
assert os.environ["ZCR_EMPTY"] == ""
assert "ZCR_TEST_PARENT_ENV" not in os.environ
assert sys.stdin.buffer.read(4) == b"xy\0z"
for fd in range(3, 64):
    try:
        os.fstat(fd)
    except OSError:
        continue
    raise AssertionError(f"unexpected inherited descriptor {fd}")
sys.stdout.buffer.write(b"child stdout\n")
sys.stderr.buffer.write(b"child stderr\n")
'''

SOURCE = r'''
import "std:process";

fn expect(result: process::Outcome, kind: i64, value: i64) bool {
    match (result) {
        case Exited(code) { return kind == 1 && value == code; }
        case Signaled(sig) { return kind == 2 && value == sig; }
        case LaunchError(err) { return kind == 3 && value == err; }
        case WaitError(_) { return false; }
    }
    return false;
}

fn main() i64 {
    let cmd: str = @PYTHON@;
    let blank: [1]str = [""];
    let empty = blank[0..0];
    let env: [2]str = ["ZCR_CHILD=x=y", "ZCR_EMPTY="];
    let args: [10]str = ["-I", "-B", @CHILD@, "echo", "", "two words",
                        ";literal", "$(literal)", "'\"\\", "\xe9\x9b\xaa"];
    if (!expect(process::run(cmd, args, env), 1, 0)) { return 10; }

    let exit_127: [5]str = ["-I", "-B", @CHILD@, "exit", "127"];
    if (!expect(process::run(cmd, exit_127, empty), 1, 127)) { return 11; }
    let signal_args: [4]str = ["-I", "-B", @CHILD@, "signal"];
    if (!expect(process::run(cmd, signal_args, empty), 2, 15)) { return 12; }
    if (!expect(process::run(@MISSING@, empty, empty), 3, -2)) { return 13; }
    if (!expect(process::run(@NOT_EXECUTABLE@, empty, empty), 3, -13)) { return 14; }
    if (!expect(process::run("python3", empty, empty), 3, -2)) { return 15; }
    if (!expect(process::run("", empty, empty), 3, -22)) { return 16; }
    let missing_eq: [1]str = ["BADENV"];
    let empty_key: [1]str = ["=X"];
    let dup: [2]str = ["ZCR_CHILD=x", "ZCR_CHILD=y"];
    if (!expect(process::run(cmd, empty, missing_eq), 3, -22)) { return 17; }
    if (!expect(process::run(cmd, empty, empty_key), 3, -22)) { return 18; }
    if (!expect(process::run(cmd, empty, dup), 3, -22)) { return 19; }
    if (!expect(process::run("/usr/bin/env", empty, empty), 1, 0)) { return 20; }
    if (!expect(process::run(@BAD_FORMAT@, empty, empty), 3, -8)) { return 22; }

    for i in 0..96 {
        if (!expect(process::run(@MISSING@, empty, empty), 3, -2)) { return 21; }
    }
    return 42;
}
'''


def exec_checked(command, work, *, status=0, **kwargs):
    p = subprocess.run([str(x) for x in command], cwd=work, capture_output=True,
                       timeout=180, **kwargs)
    assert p.returncode == status, (command, p.returncode, p.stdout, p.stderr)
    return p


def check_run(command, work, environment):
    import resource
    env = dict(environment if environment is not None else os.environ,
               **{PARENT_ONLY: "do not inherit me"})

    def descriptor_budget():
        soft, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
        # Repeated failed execs must not accumulate a descriptor in the
        # parent; 96 iterations cannot pass under this small fd budget if so.
        resource.setrlimit(resource.RLIMIT_NOFILE, (min(soft, 48), hard))

    p = exec_checked(command, work, status=42, input=b"xy\0z", env=env,
                     preexec_fn=descriptor_budget)
    assert (p.stdout, p.stderr) == (b"child stdout\n", b"child stderr\n"), p
    print(f"STD PROCESS PASS: {Path(command[0]).name}", flush=True)


def exercise(compiler, root, target, work, *, build, env=None):
    if sys.platform not in {"linux", "darwin"}:
        raise ValueError("exec subprocess acceptance requires a POSIX host")
    work = work / "subprocess acceptance"
    work.mkdir()
    child = work / "child helper.py"
    child.write_text(CHILD, encoding="utf-8")
    denied = work / "not executable"
    denied.write_text("not an executable\n", encoding="ascii")
    denied.chmod(0o600)
    bad_format = work / "bad format"
    bad_format.write_text("exit 99\n", encoding="ascii")
    bad_format.chmod(0o700)
    text = SOURCE
    for k, v in {"PYTHON": Path(sys.executable), "CHILD": child,
                 "MISSING": work / "missing executable", "NOT_EXECUTABLE": denied,
                 "BAD_FORMAT": bad_format}.items():
        text = text.replace("@" + k + "@", json.dumps(str(v), ensure_ascii=False))
    source = work / "process-test.zcr"
    source.write_text(text, encoding="utf-8")
    for name, flags in (("plain", []), ("opt", ["--opt"])):
        exe = build("process-native-" + name, source, *flags)
        check_run([exe], work, env)
        ir = work / ("process-" + name + ".ir")
        p = exec_checked([compiler, source, "--emit=ir", "--safe", "--target=" + target,
                          "--stdlib-root=" + str(root / "lib"), *flags], root, env=env)
        ir.write_bytes(p.stdout)
        runtime = work / ("interp-" + name + ".py")
        runtime.write_text("import sys\nsys.path.insert(0, " + repr(str(ROOT)) +
                           ")\nfrom ir.interp import main\nraise SystemExit(main(sys.argv))\n")
        check_run([sys.executable, "-I", "-B", runtime, ir], work, env)
    return source, work


def main():
    if sys.platform not in {"linux", "darwin"}:
        print("STD PROCESS SKIP: native Windows subprocesses are unsupported")
        return
    target = {("darwin", "arm64"): ("macos-aarch64", "zincar1.aarch64"),
              ("darwin", "x86_64"): ("macos-x86_64", "zincar1.macos"),
              ("linux", "x86_64"): ("linux-x86_64", "zincar1")}[sys.platform, platform.machine()]
    with tempfile.TemporaryDirectory(prefix="zincar-process-") as tmp:
        def build(name, source, *flags):
            exe = Path(tmp) / name
            exec_checked([CLI, "build", source, "--safe", "-o", exe, *flags], ROOT)
            return exe

        source, work = exercise(ROOT / ".build" / target[1], ROOT, target[0],
                                Path(tmp), build=build)
        if shutil.which("clang"):
            for name, flags in (("plain", []), ("opt", ["--opt"])):
                exe = build("process-llvm-" + name, source, "--backend=llvm", *flags)
                check_run([exe], work, None)
        p = subprocess.run([str(CLI), "build", str(source), "--safe", "--target=windows-x86_64",
                            "-o", str(work / "must-not-exist.exe")], cwd=ROOT,
                           capture_output=True, timeout=120)
        assert p.returncode != 0 and not (work / "must-not-exist.exe").exists(), p
        assert b"not supported on windows" in p.stderr.lower(), p.stderr
        print("STD PROCESS PASS: Windows native reports unsupported")


if __name__ == "__main__":
    main()
