"""Linux and macOS LLVM std:time runtime test: default and --opt, executing the artifacts."""
from pathlib import Path
import platform
import runpy
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def main():
    exercise = runpy.run_path(str(ROOT / "tests/time.py"))["exercise"]
    cli = ROOT / "bin/zincar"
    fixture = "tests/fixtures/time.zcr"
    duration = runpy.run_path(str(ROOT / "tests/time_duration.py"))
    wall = runpy.run_path(str(ROOT / "tests/time_wall.py"))
    host = (sys.platform, platform.machine())
    target = {("linux", "x86_64"): "linux-x86_64",
              ("darwin", "arm64"): "macos-aarch64",
              ("darwin", "x86_64"): "macos-x86_64"}[host]
    with TemporaryDirectory(prefix="time-llvm-") as directory:
        work = Path(directory)
        real, fake = duration["sources"](ROOT, work)
        wall_fake = wall["sources"](ROOT, work)
        for name, flags in (("time-llvm", ()), ("time-llvm-opt", ("--opt",))):
            exe = work / name
            cmd = [str(cli), "build", fixture, "--safe", "--target=" + target,
                   "--backend=llvm", *flags, "-o", str(exe)]
            p = subprocess.run(cmd, cwd=ROOT, capture_output=True, timeout=120)
            if p.returncode != 0:
                raise AssertionError((
                    name, "build failed", p.returncode, p.stdout, p.stderr))
            if not exe.is_file():
                raise AssertionError((name, "driver did not produce an executable"))
            exercise(exe, work, env=None)
            print(f"STD TIME LLVM PASS: {name} executed artifact", flush=True)
            for source, actual_clock in ((real, True), (fake, False)):
                cmd[2] = str(source)
                subprocess.run(cmd, cwd=ROOT, check=True, timeout=120)
                duration["run"]([exe], work, None, actual_clock)
                print(f"STD TIME LLVM PASS: {name} {source.name}", flush=True)
            cmd[2] = "tests/fixtures/time_timestamp.zcr"
            subprocess.run(cmd, cwd=ROOT, check=True, timeout=120)
            duration["run"]([exe], work, None, False)
            print(f"STD TIME LLVM PASS: {name} time_timestamp.zcr", flush=True)
            cmd[2] = "tests/fixtures/time_wall_now.zcr"
            subprocess.run(cmd, cwd=ROOT, check=True, timeout=120)
            wall["check_clock"]([exe], work)
            cmd[2] = str(wall_fake)
            subprocess.run(cmd, cwd=ROOT, check=True, timeout=120)
            if wall["run"]([exe], work, None, data=wall["SAMPLES"]):
                raise AssertionError(("unexpected fake clock LLVM output", name))
            print(f"STD TIME LLVM PASS: {name} realtime and injected clock", flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
