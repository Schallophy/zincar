#!/usr/bin/env python3
"""Interleaved benchmark for macOS arm64 native JIT vs ordinary native execution.

Four required classes are timed and measured in interleaved rounds on the same machine/input:
  1. native run, cache hit          zincar run SCRIPT
  2. native run, forced rebuild     remove the <output>.mkexe stamp, then zincar run SCRIPT
  3. JIT prepared, no cache write   zincar run --jit --no-write SCRIPT
  4. JIT tool first build           remove .build/jitc* and .build/jit_runner*, then zincar run --jit SCRIPT
                                      (empty JIT tool cache; base compiler toolchain already built)

An optional fifth row measures a completely empty .build checkout (fresh staged source copy, full
first-start cost including seed/anchor/toolchain/JIT build); enable with JIT_BENCH_COLD=1.

RSS is the maximum resident set size reported by /usr/bin/time -l: a single-process maximum over
the wrapped command tree, not the summed RSS of simultaneously live processes.
"""
import os
import pathlib
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "bin" / "zincar"
CACHE = ROOT / ".build"

STAGE_DIRS = ("bin", "bootstrap", "compiler", "seed", "cc", "asm0", "rt", "lib",
              "tools", "limits", "ir", "examples")
STAGE_FILES = ("zincarc", "bootstrap.lock")

FILTER_SRC = """fn main() i64 {
    var buf: [4096]u8 = [];
    while (1) {
        var n = 0;
        unsafe { n = sys_read(0, ptr(buf), 4096); }
        if (n <= 0) { break; }
        var off = 0;
        while (off < n) {
            var w = 0;
            unsafe { w = sys_write(1, ptr(buf) + off, n - off); }
            if (w <= 0) { return 1; }
            off = off + w;
        }
    }
    return 0;
}
"""


def must(ok, message, detail=None):
    if not ok:
        if detail is not None:
            sys.stderr.write(str(detail) + "\n")
        raise AssertionError(message)


def native_out(script):
    return CACHE / "run" / pathlib.Path(script).stem


def remove_jit_tools():
    for name in ("jitc.macos-aarch64", "jit_runner.macos-aarch64"):
        p = CACHE / name
        try:
            p.unlink()
        except FileNotFoundError:
            pass
    # Any previous interrupted temporary artifacts are also part of an empty JIT cache.
    for p in CACHE.glob("jit_runner.*.tmp"):
        try:
            p.unlink()
        except OSError:
            pass


def stage_checkout(dest, scripts):
    dest.mkdir(parents=True, exist_ok=False)
    for name in STAGE_DIRS:
        shutil.copytree(ROOT / name, dest / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in STAGE_FILES:
        shutil.copy2(ROOT / name, dest / name)
    for name, text in scripts.items():
        (dest / name).write_text(text)
    return dest


def command_for(mode, script, staged=None):
    if mode == "native-cache":
        return [str(CLI), "run", str(script)], ROOT
    if mode == "native-rebuild":
        return [str(CLI), "run", str(script)], ROOT
    if mode == "jit-prepared":
        return [str(CLI), "run", "--jit", "--no-write", str(script)], ROOT
    if mode == "jit-first-build":
        return [str(CLI), "run", "--jit", str(script)], ROOT
    if mode == "jit-full-cold":
        return [str(staged / "bin" / "zincar"), "run", "--jit", str(staged / pathlib.Path(script).name)], staged
    raise AssertionError(mode)


def prepare_mode(mode, script, staged_factory):
    if mode == "native-rebuild":
        stamp = pathlib.Path(str(native_out(script)) + ".mkexe")
        try:
            stamp.unlink()
        except FileNotFoundError:
            pass
        return None
    if mode == "jit-first-build":
        remove_jit_tools()
        return None
    if mode == "jit-full-cold":
        scripts = {
            "empty.zcr": EMPTY_SRC,
            "filter.zcr": FILTER_SRC,
        }
        return staged_factory(scripts)
    return None


def verify_and_timing(argv, cwd, data):
    t0 = time.perf_counter_ns()
    p = subprocess.Popen(argv, cwd=cwd,
                         stdin=subprocess.DEVNULL if data is None else subprocess.PIPE,
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if data is None:
        out, err = p.communicate()
        total = (time.perf_counter_ns() - t0) / 1e6
        must(p.returncode == 0 and out == b"" and err == b"",
             "empty benchmark command failed", (argv, p.returncode, out, err))
        return None, total
    p.stdin.write(data)
    p.stdin.flush()
    p.stdin.close()
    first = p.stdout.read(1)
    first_ms = (time.perf_counter_ns() - t0) / 1e6
    rest = p.stdout.read()
    err = p.stderr.read()
    rc = p.wait()
    total = (time.perf_counter_ns() - t0) / 1e6
    must(rc == 0 and first + rest == data and err == b"",
         "filter benchmark command failed", (argv, rc, first + rest == data, err))
    return first_ms, total


def verify_and_rss(argv, cwd, data):
    r = subprocess.run(["/usr/bin/time", "-l", *argv], cwd=cwd,
                       input=data if data is not None else b"",
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if data is None:
        must(r.returncode == 0 and r.stdout == b"", "RSS empty command failed", (argv, r.returncode, r.stdout, r.stderr[-500:]))
    else:
        must(r.returncode == 0 and r.stdout == data, "RSS filter command failed", (argv, r.returncode, len(r.stdout), r.stderr[-500:]))
    m = re.search(rb"\s*(\d+)\s+maximum resident set size", r.stderr)
    must(m is not None, "cannot parse /usr/bin/time -l output", r.stderr[-1000:])
    return int(m.group(1)) / (1024.0 * 1024.0)


EMPTY_SRC = "fn main() { return 0; }\n"


def main():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        print("SKIP: JIT benchmark runs only on macOS arm64")
        return 0
    repeats = int(os.environ.get("JIT_BENCH_REPEATS", "15"))
    cold_repeats = int(os.environ.get("JIT_BENCH_COLD_REPEATS", "3"))
    include_cold = os.environ.get("JIT_BENCH_COLD", "0") == "1"
    modes = ["native-cache", "native-rebuild", "jit-prepared", "jit-first-build"]
    if include_cold:
        modes.append("jit-full-cold")
    with tempfile.TemporaryDirectory(prefix="zincar-jit-bench-") as d:
        work = pathlib.Path(d)
        scripts = {"empty.zcr": EMPTY_SRC, "filter.zcr": FILTER_SRC}
        for name, text in scripts.items():
            (work / name).write_text(text)
        cases = [("empty script", work / "empty.zcr", None),
                 ("small stdin filter (1024 B)", work / "filter.zcr",
                  b"the quick brown fox jumps over the lazy dog\n" * 24)]

        def staged_factory(files):
            return stage_checkout(work / ("cold-%d-%d" % (os.getpid(), time.perf_counter_ns())), files)

        # Warm the ordinary native cache and prepare JIT tools before measuring.
        prepared = subprocess.run([str(CLI), "prepare-jit"], cwd=ROOT,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        must(prepared.returncode == 0, "prepare-jit failed", prepared)
        for _, path, data in cases:
            p = subprocess.run([str(CLI), "run", str(path)], cwd=ROOT,
                               input=data if data is not None else b"",
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            must(p.returncode == 0, "native warmup failed", p)
            p = subprocess.run([str(CLI), "run", "--jit", "--no-write", str(path)], cwd=ROOT,
                               input=data if data is not None else b"",
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE)
            must(p.returncode == 0, "JIT warmup failed", p)

        results = {}
        for mode in modes:
            for case_name, _, _ in cases:
                results[(mode, case_name)] = {"first": [], "total": [], "rss": []}

        timed_rounds = repeats
        for rnd in range(timed_rounds):
            order = list(modes)
            if rnd % 2 == 1:
                order.reverse()
            for mode in order:
                if mode == "jit-full-cold" and rnd >= cold_repeats:
                    continue
                for case_name, path, data in (cases if rnd % 2 == 0 else list(reversed(cases))):
                    if mode == "jit-full-cold":
                        staged = staged_factory(scripts)
                    else:
                        staged = None
                        prepare_mode(mode, path, staged_factory)
                    try:
                        argv, cwd = command_for(mode, path if staged is None else staged / path.name, staged)
                        first, total = verify_and_timing(argv, cwd, data)
                    finally:
                        if staged is not None:
                            shutil.rmtree(staged, ignore_errors=True)
                    if first is not None:
                        results[(mode, case_name)]["first"].append(first)
                    results[(mode, case_name)]["total"].append(total)

        rss_rounds = min(timed_rounds, max(5, repeats // 2))
        for rnd in range(rss_rounds):
            order = list(modes)
            if rnd % 2 == 1:
                order.reverse()
            for mode in order:
                if mode == "jit-full-cold" and rnd >= cold_repeats:
                    continue
                for case_name, path, data in (cases if rnd % 2 == 0 else list(reversed(cases))):
                    staged = None
                    if mode == "jit-full-cold":
                        staged = staged_factory(scripts)
                    elif mode in ("native-rebuild", "jit-first-build"):
                        prepare_mode(mode, path, staged_factory)
                    try:
                        argv, cwd = command_for(mode, path if staged is None else staged / path.name, staged)
                        results[(mode, case_name)]["rss"].append(verify_and_rss(argv, cwd, data))
                    finally:
                        if staged is not None:
                            shutil.rmtree(staged, ignore_errors=True)
        # Leave the real tool cache prepared and the native cache warm after destructive rows.
        prepared = subprocess.run([str(CLI), "prepare-jit"], cwd=ROOT,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        must(prepared.returncode == 0, "final prepare-jit failed", prepared)

    labels = {
        "native-cache": "native run (cache hit)",
        "native-rebuild": "native run (forced rebuild)",
        "jit-prepared": "jit run (prepared, --no-write, no script cache)",
        "jit-first-build": "jit tool first build (JIT tool cache empty)",
        "jit-full-cold": "jit full cold checkout (empty .build)",
    }
    print("RSS = /usr/bin/time -l maximum resident set size: single-process maximum across the"
          " process tree, not the sum of simultaneously live processes.")
    print("| Mode | Case | First output (ms) | Total (ms) | Peak RSS (MiB, single-process max) |")
    print("| --- | --- | ---: | ---: | ---: |")
    for mode in modes:
        for case_name, _, _ in cases:
            r = results[(mode, case_name)]
            first = "-" if not r["first"] else "%.2f" % statistics.median(r["first"])
            total = statistics.median(r["total"])
            rss = statistics.median(r["rss"])
            print("| %s | %s | %s | %.2f | %.1f |" % (labels[mode], case_name, first, total, rss))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
