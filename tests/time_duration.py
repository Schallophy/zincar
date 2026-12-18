"""Run real waits and compile the same API against a scripted clock."""
from pathlib import Path
import shutil
import subprocess
import sys
import time

REAL = Path("tests/fixtures/time_duration.zcr")
FAKE = Path("tests/fixtures/time_duration_fake.zcr")
CLOCK = Path("tests/fixtures/time_fake_clock.zcr")


def run(argv, work, env, real):
    # Use the high-resolution elapsed counter on Windows too; older CPython
    # versions use a coarse clock for monotonic_ns().
    start = time.perf_counter_ns() if real else 0
    p = subprocess.run(argv, cwd=work, env=env, capture_output=True, timeout=15)
    if p.returncode or p.stdout or p.stderr:
        raise AssertionError((argv, p.returncode, p.stdout, p.stderr))
    if real:
        elapsed = time.perf_counter_ns() - start
        if elapsed < 50_000_000:
            raise AssertionError((argv, f"returned before the two 25 ms waits: {elapsed} ns"))


def sources(root, work):
    fake = work / "injected-time"
    fake.mkdir()
    shutil.copyfile(root / "lib/time.zcr", fake / "time.zcr")
    shutil.copyfile(root / "lib/time_wall_clock.zcr", fake / "time_wall_clock.zcr")
    shutil.copyfile(root / CLOCK, fake / "time_clock.zcr")
    shutil.copyfile(root / FAKE, fake / "main.zcr")
    return root / REAL, fake / "main.zcr"


def run_interpreted(root, work, compiler, target, cases, env):
    for name, source, real in cases:
        ir = work / (name + ".ir")
        p = subprocess.run(
            [compiler, source.as_posix(), "--safe", "--emit=ir", "--target=" + target,
             "--stdlib-root=" + (root / "lib").as_posix()],
            cwd=root, env=env, capture_output=True, timeout=90)
        if p.returncode or p.stderr:
            raise AssertionError((name, "IR emission", p.returncode, p.stderr))
        ir.write_bytes(p.stdout)
        run([sys.executable, "-I", "-B", root / "ir/interp.py", ir], work, env, real)
        print(f"STD TIME IR PASS {name}", flush=True)
