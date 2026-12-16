"""Linux LLVM std:time runtime test: default and --opt, executing the artifacts."""
from pathlib import Path
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def main():
    exercise = runpy.run_path(str(ROOT / "tests/time.py"))["exercise"]
    cli = ROOT / "bin/zincar"
    fixture = "tests/fixtures/time.zcr"
    with TemporaryDirectory(prefix="time-llvm-") as directory:
        work = Path(directory)
        for name, flags in (("time-llvm", ()), ("time-llvm-opt", ("--opt",))):
            exe = work / name
            cmd = [str(cli), "build", fixture, "--safe", "--target=linux-x86_64",
                   "--backend=llvm", *flags, "-o", str(exe)]
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=120)
            if p.returncode != 0:
                raise AssertionError((
                    name, "build failed", p.returncode, p.stdout, p.stderr))
            if not exe.is_file():
                raise AssertionError((name, "driver did not produce an executable"))
            exercise(exe, work, env=None)
            print(f"STD TIME LLVM PASS: {name} executed artifact", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
