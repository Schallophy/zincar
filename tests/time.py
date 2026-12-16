"""Shared std:time monotonic clock test for Linux, macOS and Windows.

Runs the fixture twice with a short wait between processes. Inside each run the
fixture verifies consecutive readings never decrease and eventually advance;
the driver checks monotonicity across the wait, then compares the fixture's
elapsed span with the host monotonic clock using a wide tolerance so process
startup does not matter, while microsecond or raw-tick units are rejected.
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
    host_before = time.monotonic_ns()
    first, last = _run_once(exe, work, env)
    wait_begin = time.monotonic_ns()
    time.sleep(0.05)
    wait_end = time.monotonic_ns()
    first2, last2 = _run_once(exe, work, env)
    host_after = time.monotonic_ns()
    if first2 <= last:
        raise AssertionError(("monotonic clock went backwards across wait", last, first2))
    if last2 <= first2:
        raise AssertionError(("second run did not advance", first2, last2))
    # The inter-process wait is inside the fixture span. The host interval
    # including both launches encloses it. A slow launch of the first new
    # executable must not inflate the lower bound.
    fixture_span = first2 - last
    if fixture_span * 10 < wait_end - wait_begin or fixture_span > (host_after - host_before) * 10:
        raise AssertionError((
            "fixture readings are not nanosecond-scale against host monotonic clock",
            "fixture_span", fixture_span, "wait_span", wait_end - wait_begin))
    print("STD TIME PASS: nondecreasing consecutive readings, advancement after short wait, "
          "and host monotonic scale within 10x tolerance", flush=True)
