"""Wall clock acceptance: OS realtime bracket, native/IR, and injected epochs."""
from datetime import datetime
from pathlib import Path
import re
import shutil
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path("tests/fixtures/time_wall_now.zcr")
FAKE = Path("tests/fixtures/time_wall_fake.zcr")
PROVIDER = Path("tests/fixtures/time_fake_wall_clock.zcr")
DECODE = Path("tests/fixtures/time_wall_decode.zcr")
NS = 1_000_000_000
SAMPLES = bytes(range(1, 16))


def run(argv, work, env, *, data=None):
    p = subprocess.run(argv, cwd=work, env=env, input=data, capture_output=True, timeout=15)
    if p.returncode or p.stderr:
        raise AssertionError((argv, p.returncode, p.stdout, p.stderr))
    return p.stdout.replace(b"\r\n", b"\n")


def timestamp(data):
    m = re.fullmatch(rb"(\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d)(?:\.(\d{1,9}))?Z\n", data)
    if m is None:
        raise AssertionError(("invalid wall clock output", data))
    diff = datetime.fromisoformat(m[1].decode("ascii")) - datetime(1970, 1, 1)
    nanos = int((m[2] or b"0").ljust(9, b"0"))
    return (diff.days * 86400 + diff.seconds) * NS + nanos


def check_clock(argv, work, env=None):

    def reading():
        before = time.time_ns()
        sample = timestamp(run(argv, work, env))
        after = time.time_ns()
        # Python and the tested API may have different platform quantization.
        slack = 20_000_000
        if not before - slack <= sample <= after + slack:
            raise AssertionError(("not in host Unix realtime bracket", before, sample, after))
        return before, sample, after

    start_perf = time.perf_counter_ns()
    starts = reading()
    time.sleep(0.080)
    ends = reading()
    total_perf = time.perf_counter_ns() - start_perf
    realtime_span = ends[2] - starts[0]
    # Do not require chronological order across a genuine host clock jump;
    # the bracket still enforces that each individual read is wall time.
    if abs(realtime_span - total_perf) < 20_000_000:
        gap = ends[1] - starts[1]
        if not ends[0] - starts[2] - 40_000_000 <= gap <= realtime_span + 40_000_000:
            raise AssertionError(("epoch sampling did not advance at host wall-clock scale", starts, ends))


def sources(root, work):
    fake = work / "injected-wall"
    fake.mkdir()
    shutil.copyfile(root / PROVIDER, fake / "time_wall_clock.zcr")
    shutil.copyfile(root / FAKE, fake / "main.zcr")
    return fake / "main.zcr", (fake / "time_wall_clock.zcr",)


def exercise(compiler, root, target, work, *, build, relative_output, env=None):
    fake, fake_modules = sources(root, work)
    for suffix, flags in (("default", ()), ("opt", ("--opt",))):
        for tag, fixture in (("real", FIXTURE), ("fake", fake), ("decode", DECODE)):
            actual = tag == "real"
            name = f"time-wall-{tag}-{suffix}"
            module_paths = fake_modules if tag == "fake" else ()
            module_args = tuple(arg for path in module_paths
                                for arg in ("--module-source", str(relative_output(path))))
            if actual:
                check_clock([build(name, fixture, *flags, *module_args)], work, env)
            elif run([build(name, relative_output(fake) if tag == "fake" else fixture,
                            *flags, *module_args)],
                     work, env, data=SAMPLES if tag == "fake" else None):
                raise AssertionError(("unexpected fake clock output", name))
            ir = work / (name + ".ir")
            ir_paths = (fake_modules if tag == "fake" else
                        (Path("lib/time_wall_clock.zcr"),) if tag == "decode" else ())
            ir_modules = ["--module-source=" + path.as_posix() for path in ir_paths]
            p = subprocess.run([compiler, fixture, "--safe", "--emit=ir", "--target=" + target,
                                "--stdlib-root=" + (root / "lib").as_posix(), *flags, *ir_modules],
                               cwd=root, env=env, capture_output=True, timeout=90)
            if p.returncode or p.stderr or not p.stdout:
                raise AssertionError((name, "IR emission", p.returncode, p.stderr))
            ir.write_bytes(p.stdout)
            argv = [sys.executable, "-I", "-B", ROOT / "ir/interp.py", ir]
            if actual:
                check_clock(argv, work, env)
            elif run(argv, work, env, data=SAMPLES if tag == "fake" else None):
                raise AssertionError(("unexpected fake clock IR output", name))
        print(f"STD WALL TIME PASS: {suffix} (native contract, IR realtime, injected epoch and errors)", flush=True)
