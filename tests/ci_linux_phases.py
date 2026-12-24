"""Compare the Linux historical and native cold paths concurrently."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import resource
import signal
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = Path(__file__).resolve()
REPORT = "LINUX_PHASE_METRICS="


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


def workload(root, sha, python, minor, receipt):
    validate_checkout(root, sha)
    if sys.version_info[:2] != (3, minor) or Path(sys.executable).resolve() != python.resolve():
        raise ValueError(f"incorrect interpreter for lane 3.{minor}: {sys.executable}, {sys.version}")
    probe = subprocess.check_output(
        ["python3", "-I", "-B", "-c", "import sys; print(sys.executable)"], text=True)
    if Path(probe.strip()).resolve() != python.resolve():
        raise ValueError(f"python3 shebang would use a different interpreter: {probe.strip()}")

    def phase(command):
        start = time.monotonic()
        subprocess.run(command, cwd=root, check=True)
        return time.monotonic() - start

    receipt = receipt.resolve()
    if receipt.is_relative_to(root) or os.path.lexists(receipt):
        raise ValueError("cold pair requires a fresh directory outside the checkout")
    if minor == 9 and os.path.lexists(root / "bootstrap.lock"):
        # Keep the full independent historical oracle (including its policy
        # gates) on the Python floor. No prebuilt artifact is supplied.
        absent = receipt.parent / "absent-historical-artifact"
        if os.path.lexists(absent):
            raise ValueError("historical comparison must start from source")
        route = "historical-source"
        cold = phase([python, "-I", "-B", "tools/anchor_artifact.py",
                      "verify", absent, "--manifest-sha256", "0" * 64,
                      "--result", receipt])
    else:
        # The modern root builds the current pair without Python or historical
        # anchors. The lane still independently tests zscan under Python 3.12.
        route = "native-source"
        cold = phase(["sh", "tools/bootstrap.sh", "--toolchain", receipt])
    if os.path.lexists(root / ".build"):
        raise ValueError("cold bootstrap kept checkout-local outputs")
    smoke = phase([python, "-I", "-B", "tests/zscan_smoke.py"]) if minor == 12 else None
    cpu = resource.getrusage(resource.RUSAGE_CHILDREN)
    print(REPORT + json.dumps({"version": sys.version.split()[0], "route": route,
                               "cold_s": cold, "smoke_s": smoke,
                               "cpu_s": cpu.ru_utime + cpu.ru_stime}), flush=True)


def compare_pairs(historical, native, *, both_native=False):
    for old_name, new_name in (("compiler", "zincar1"), ("assembler", "zincar-as")):
        old_path = historical / (new_name if both_native else old_name)
        new_path = native / new_name
        if (not old_path.is_file() or not new_path.is_file() or
                old_path.is_symlink() or new_path.is_symlink()):
            raise ValueError(f"missing regular cold comparison tool: {old_name}")
        old_bytes, new_bytes = old_path.read_bytes(), new_path.read_bytes()
        if not old_bytes or old_bytes != new_bytes:
            raise ValueError(f"historical/native cold {old_name} mismatch")
        print(f"LINUX COLD PAIR MATCH {old_name}: {hashlib.sha256(new_bytes).hexdigest()}",
              flush=True)


def signal_groups(active, how):
    for proc in active:
        try:
            os.killpg(proc.pid, how)
        except ProcessLookupError:
            pass


def supervise(commands, *, parallel, timeout, lane_timeouts=None):
    """Each command owns a process group and independent output log."""
    active, all_started = {}, []
    started = time.monotonic()
    try:
        for name, (argv, cwd, env, log) in commands.items():
            with log.open("wb") as out:
                proc = subprocess.Popen(argv, cwd=cwd, env=env, stdout=out,
                                        stderr=subprocess.STDOUT, start_new_session=True)
            all_started.append(proc)
            active[proc] = (name, time.monotonic() + (lane_timeouts or {}).get(name, timeout))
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


def prepare_lanes(sha, cold39, cold312, py39, py312, directory):
    roots = {9: cold39.resolve(strict=True), 12: cold312.resolve(strict=True)}
    if (roots[9] == roots[12] or roots[9].is_relative_to(roots[12])
            or roots[12].is_relative_to(roots[9])):
        raise ValueError("Linux Python lanes require separate checkouts")
    for root in roots.values():
        validate_checkout(root, sha)
    py = {9: py39.resolve(strict=True), 12: py312.resolve(strict=True)}
    if py[9] == py[12]:
        raise ValueError("Linux Python lanes require separate interpreters")
    native = not os.path.lexists(roots[9] / "bootstrap.lock")
    if native != (not os.path.lexists(roots[12] / "bootstrap.lock")):
        raise ValueError("cold lanes disagree on source-root selection")
    commands = {}
    receipts = {}
    for minor, root in roots.items():
        python = py[minor]
        scratch = Path(directory) / f"py3{minor}-tmp"
        scratch.mkdir()
        receipts[minor] = scratch / "verified-pair"
        log = Path(directory) / f"py3{minor}.log"
        env = python_env(python, sha)
        env.update({key: str(scratch) for key in ("TMPDIR", "TEMP", "TMP")})
        name = ("Native source (Python 3.9 proof harness)" if native else
                "Historical source (Python 3.9)") if minor == 9 else "Native source + Python 3.12 zscan"
        commands[name] = (
            [python, "-I", "-B", SCRIPT, "--worker", root, sha, python, str(minor), receipts[minor]],
            root, env, log,
        )
    return commands, receipts, native


def print_logs(commands):
    for name, (_, _, _, log) in commands.items():
        if log.exists():
            print(f"--- {name} output ---")
            for line in log.read_text(errors="replace").splitlines():
                print(f"| {line}")


def run_lanes(sha, cold39, cold312, py39, py312):
    with tempfile.TemporaryDirectory(prefix="zincar-linux-cold-") as directory:
        commands, receipts, native = prepare_lanes(sha, cold39, cold312, py39, py312, directory)
        try:
            elapsed = supervise(commands, parallel=True, timeout=300)
            compare_pairs(receipts[9], receipts[12], both_native=native)
        finally:
            print_logs(commands)
        print(f"LINUX COLD PHASES PASS: {elapsed:.3f} s total", flush=True)


def main(argv):
    if len(argv) == 6 and argv[0] == "--worker":
        work, sha, python, minor, receipt = argv[1:]
        return workload(Path(work), sha, Path(python), int(minor), Path(receipt))
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("sha")
    parser.add_argument("cold39", type=Path)
    parser.add_argument("cold312", type=Path)
    parser.add_argument("python39", type=Path)
    parser.add_argument("python312", type=Path)
    args = parser.parse_args(argv)
    # Cancellation follows the same finally path as failures and deadlines.
    def cancelled(signum, frame):
        raise KeyboardInterrupt(f"cancelled ({signum})")
    signal.signal(signal.SIGTERM, cancelled)
    run_lanes(args.sha, args.cold39, args.cold312, args.python39, args.python312)


if __name__ == "__main__":
    main(sys.argv[1:])
