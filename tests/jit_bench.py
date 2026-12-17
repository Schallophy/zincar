#!/usr/bin/env python3
"""Benchmark macOS arm64 JIT vs ordinary native execution on the same machine/input.

Reports first-output latency, total wall time, and peak RSS. A warm shell is used for both paths
(tools and the ordinary native build cache already exist); each measured point is the median of
repeated independent process launches. Only the public CLI is used.
"""
import os
import pathlib
import platform
import re
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"


def measure_timing(argv, data, repeats):
    totals = []
    firsts = []
    for _ in range(repeats):
        t0 = time.perf_counter_ns()
        p = subprocess.Popen(argv, cwd=ROOT, stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if data is not None:
            p.stdin.write(data)
            p.stdin.flush()
            p.stdin.close()
            first = p.stdout.read(1)
            t_first = time.perf_counter_ns() - t0
            rest = p.stdout.read()
            err = p.stderr.read()
            rc = p.wait()
            if rc != 0 or first + rest != data:
                raise AssertionError((argv, rc, first + rest, err))
            firsts.append((t_first) / 1e6)
        else:
            out, err = p.communicate()
            rc = p.returncode
            if rc != 0 or out != b"" or err != b"":
                raise AssertionError((argv, rc, out, err))
        totals.append((time.perf_counter_ns() - t0) / 1e6)
    return firsts, totals


def measure_rss(argv, data, repeats):
    values = []
    for _ in range(repeats):
        r = subprocess.run(["/usr/bin/time", "-l", *argv], cwd=ROOT,
                           input=data if data is not None else b"",
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        if r.returncode != 0:
            raise AssertionError((argv, r.returncode, r.stderr[-1000:]))
        m = re.search(rb"\s*(\d+)\s+maximum resident set size", r.stderr)
        if not m:
            raise AssertionError("cannot parse /usr/bin/time -l output: " + r.stderr.decode(errors="replace"))
        values.append(int(m.group(1)) / (1024.0 * 1024.0))
    return values


def main():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        print("SKIP: JIT benchmark runs only on macOS arm64")
        return 0
    repeats = int(os.environ.get("JIT_BENCH_REPEATS", "15"))
    with tempfile.TemporaryDirectory(prefix="zincar-jit-bench-") as d:
        work = pathlib.Path(d)
        empty = work / "empty.zcr"
        empty.write_text("fn main() { return 0; }\n")
        filt = work / "filter.zcr"
        filt.write_text(
            "fn main() i64 {\n"
            "    var buf: [4096]u8 = [];\n"
            "    while (1) {\n"
            "        var n = 0;\n"
            "        unsafe { n = sys_read(0, ptr(buf), 4096); }\n"
            "        if (n <= 0) { break; }\n"
            "        var off = 0;\n"
            "        while (off < n) {\n"
            "            var w = 0;\n"
            "            unsafe { w = sys_write(1, ptr(buf) + off, n - off); }\n"
            "            if (w <= 0) { return 1; }\n"
            "            off = off + w;\n"
            "        }\n"
            "    }\n"
            "    return 0;\n"
            "}\n")
        input_data = b"the quick brown fox jumps over the lazy dog\n" * 24

        modes = [
            ("native (zincar run)", lambda p: [str(CLI), "run", str(p)]),
            ("jit (zincar run --jit)", lambda p: [str(CLI), "run", "--jit", str(p)]),
        ]
        cases = [("empty script", empty, None), ("small stdin filter (1024 B)", filt, input_data)]
        # Warm both paths so tool bootstrap and the native build cache are outside the measurements.
        for _, mk in modes:
            for _, path, data in cases:
                argv = mk(path)
                p = subprocess.run(argv, cwd=ROOT, input=data if data is not None else b"",
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
                if p.returncode != 0:
                    raise AssertionError((argv, p.returncode, p.stderr))
            inputs = measure_timing(mk(filt), input_data, 2)
            measure_rss(mk(empty), None, 1)

        rows = []
        for mode_name, mk in modes:
            for case_name, path, data in cases:
                argv = mk(path)
                firsts, totals = measure_timing(argv, data, repeats)
                rss = measure_rss(argv, data, max(3, repeats // 3))
                rows.append({
                    "mode": mode_name,
                    "case": case_name,
                    "first": statistics.median(firsts) if firsts else None,
                    "total": statistics.median(totals),
                    "rss": statistics.median(rss),
                })

    print("| Mode | Case | First output (ms) | Total (ms) | Peak RSS (MiB) |")
    print("| --- | --- | ---: | ---: | ---: |")
    for r in rows:
        first = "-" if r["first"] is None else "%.2f" % r["first"]
        print("| %s | %s | %s | %.2f | %.1f |" % (r["mode"], r["case"], first, r["total"], r["rss"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
