"""Optional Linux timing pilot; no changes to the production job."""

import argparse
import json
import os
from pathlib import Path
import re
import resource
import signal
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(__file__).resolve()
REPORT = "LINUX_PHASE_METRICS="
MODES = ("serial", "parallel", "parallel", "serial")


def validate_checkout(root, sha):
    if not re.fullmatch(r"[a-f0-9]{40}", sha):
        raise ValueError("expected a full triggering Git SHA")
    def git(*args):
        return subprocess.check_output(
            ["git", "-C", root, *args], text=True, timeout=45).strip()
    if git("rev-parse", "HEAD") != sha or git("status", "--porcelain"):
        raise ValueError(f"expected clean checkout of {sha}: {root}")
    if os.path.lexists(root / ".build"):
        raise ValueError(f"unexpected prebuilt tools: {root}")


def python_env(python, sha):
    env = dict(os.environ)
    for key in ("PYTHONPATH", "PYTHONHOME", "VIRTUAL_ENV", "RT", "BOOTSTRAP_DIR"):
        env.pop(key, None)
    # Both nested shebangs and the public launcher's PY override must point to
    # the lane interpreter. setup-python does not mutate global GITHUB_PATH.
    env["PATH"] = str(python.parent) + os.pathsep + os.defpath
    env["PY"] = str(python)
    env["GITHUB_ACTIONS"] = "true"
    env["GITHUB_SHA"] = sha
    return env


def workload(root, sha, python, minor):
    validate_checkout(root, sha)
    if sys.version_info[:2] != (3, minor) or Path(sys.executable).resolve() != python.resolve():
        raise ValueError(f"incorrect interpreter for lane 3.{minor}: {sys.executable}, {sys.version}")
    probe = subprocess.check_output(
        ["python3", "-I", "-B", "-c", "import sys; print(sys.executable)"], text=True)
    if Path(probe.strip()).resolve() != python.resolve():
        raise ValueError(f"python3 shebang would use a different interpreter: {probe.strip()}")

    def phase(script, *args):
        start = time.monotonic()
        subprocess.run([python, "-I", "-B", script, *args], cwd=root, check=True)
        return time.monotonic() - start

    cold = phase("tests/ci_source_install.py", "cold", "linux-x86_64")
    if os.path.lexists(root / ".build"):
        raise ValueError("cold bootstrap kept checkout-local outputs")
    smoke = phase("tests/zscan_smoke.py") if minor == 12 else None
    cpu = resource.getrusage(resource.RUSAGE_CHILDREN)
    print(REPORT + json.dumps({"version": sys.version.split()[0], "cold_s": cold,
                               "smoke_s": smoke, "cpu_s": cpu.ru_utime + cpu.ru_stime}),
          flush=True)


def signal_groups(active, how):
    for proc in active:
        try:
            os.killpg(proc.pid, how)
        except ProcessLookupError:
            pass


def supervise(commands, *, parallel, timeout):
    """Each command owns a process group and independent output log."""
    active, all_started = {}, []
    started = time.monotonic()
    try:
        for name, (argv, cwd, env, log) in commands.items():
            with log.open("wb") as out:
                proc = subprocess.Popen(argv, cwd=cwd, env=env, stdout=out,
                                        stderr=subprocess.STDOUT, start_new_session=True)
            all_started.append(proc)
            active[proc] = (name, time.monotonic() + timeout)
            if not parallel:
                wait(active)
        wait(active)
        return time.monotonic() - started
    finally:
        # Include leaders that already exited; their workers can still be alive.
        signal_groups(all_started, signal.SIGTERM)
        if active:
            time.sleep(0.1)
        signal_groups(all_started, signal.SIGKILL)
        for proc in all_started:
            proc.wait(timeout=5)


def wait(active):
    while active:
        for proc, (name, deadline) in tuple(active.items()):
            status = proc.poll()
            if status is not None:
                active.pop(proc)
                if status != 0:
                    raise RuntimeError(f"{name} failed (exit {status})")
            elif time.monotonic() >= deadline:
                raise TimeoutError(f"{name} exceeded its lane deadline")
        if active:
            time.sleep(0.05)


def private_checkout(work, sha):
    subprocess.run(["git", "clone", "--quiet", "--no-hardlinks", "--no-checkout", ROOT, work],
                   check=True, timeout=60)
    subprocess.run(["git", "-C", work, "checkout", "--quiet", "--detach", sha],
                   check=True, timeout=60)
    validate_checkout(work, sha)


def compare(sha, interpreters, *, modes=MODES):
    validate_checkout(ROOT, sha)
    affinity = len(os.sched_getaffinity(0))
    cpu_max = Path("/sys/fs/cgroup/cpu.max")
    quota = cpu_max.read_text().strip() if cpu_max.is_file() else "unavailable"
    print(f"Linux timing pilot {sha}: affinity_cpus={affinity}, cpu.max={quota}", flush=True)
    results = {"serial": [], "parallel": []}
    with tempfile.TemporaryDirectory(prefix="zincar-linux-phases-") as directory:
        for index, mode in enumerate(modes):
            commands = {}
            for minor, python in interpreters.items():
                prefix = Path(directory) / f"{index}-{mode}-py3{minor}"
                private_checkout(prefix, sha)
                log = prefix.with_suffix(".log")
                scratch = prefix.with_suffix(".tmp")
                scratch.mkdir()
                env = python_env(python, sha)
                env.update({key: str(scratch) for key in ("TMPDIR", "TEMP", "TMP")})
                commands[f"Python 3.{minor}"] = (
                    [python, "-I", "-B", SCRIPT, "--worker", prefix, sha, python, str(minor)],
                    prefix, env, log,
                )
            try:
                elapsed = supervise(commands, parallel=mode == "parallel", timeout=300)
            finally:
                for name, (_, _, _, log) in commands.items():
                    if log.exists():
                        print(f"--- {mode} sample {index + 1}, {name} output ---")
                        for line in log.read_text(errors="replace").splitlines():
                            print(f"| {line}")
            lanes = {}
            for name, (_, _, _, log) in commands.items():
                metrics, = [line[len(REPORT):] for line in log.read_text().splitlines()
                            if line.startswith(REPORT)]
                lanes[name] = json.loads(metrics)
            results[mode].append(elapsed)
            print(f"LINUX_PHASE_SAMPLE {json.dumps({'mode': mode, 'wall_s': elapsed, 'lanes': lanes})}",
                  flush=True)
    serial, parallel = (statistics.median(results[m]) for m in ("serial", "parallel"))
    print(f"LINUX_PHASE_COMPARISON serial={serial:.3f}s parallel={parallel:.3f}s "
          f"delta={serial - parallel:+.3f}s (whole Linux check not measured)", flush=True)


def main(argv):
    if len(argv) == 5 and argv[0] == "--worker":
        work, sha, python, minor = argv[1:]
        return workload(Path(work), sha, Path(python), int(minor))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sha")
    parser.add_argument("python39", type=Path)
    parser.add_argument("python312", type=Path)
    parser.add_argument("--quick", action="store_true", help="local two-sample smoke only")
    args = parser.parse_args(argv)
    # Cancellation follows the same finally path as failures and deadlines.
    def cancelled(signum, frame):
        raise KeyboardInterrupt(f"cancelled ({signum})")
    signal.signal(signal.SIGTERM, cancelled)
    compare(args.sha, {9: args.python39.resolve(strict=True), 12: args.python312.resolve(strict=True)},
            modes=("serial", "parallel") if args.quick else MODES)


if __name__ == "__main__":
    main(sys.argv[1:])
