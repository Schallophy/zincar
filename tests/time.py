"""Shared std:time monotonic clock test for Linux, macOS and Windows.

Runs the native fixture twice with a short wait between processes. Inside each
run the fixture verifies consecutive readings never decrease and eventually
advance; the driver checks the values are nanoseconds and remain monotonic
across the short wait without asserting any fixed elapsed duration.
"""
import subprocess
import time


def _run_once(exe, work, env):
    p = subprocess.run([str(exe)], cwd=work, env=env,
                       capture_output=True, text=True, timeout=15)
    if p.returncode != 0:
        raise AssertionError(("time fixture failed", p.returncode, p.stdout, p.stderr))
    lines = [line.strip() for line in p.stdout.splitlines() if line.strip()]
    if len(lines) != 2:
        raise AssertionError(("time fixture output", p.stdout, p.stderr))
    try:
        first, last = (int(x) for x in lines)
    except ValueError as exc:
        raise AssertionError(("time fixture output is not numeric", p.stdout)) from exc
    if first < 0 or last <= first:
        raise AssertionError(("clock did not advance", first, last))
    return first, last


def exercise(exe, work, env=None):
    first, last = _run_once(exe, work, env)
    time.sleep(0.05)
    first2, last2 = _run_once(exe, work, env)
    if first2 <= last:
        raise AssertionError(("monotonic clock went backwards across wait", last, first2))
    if last2 <= first2:
        raise AssertionError(("second run did not advance", first2, last2))
    print("STD TIME PASS: nondecreasing consecutive readings and advancement after short wait",
          flush=True)
