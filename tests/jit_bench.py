#!/usr/bin/env python3
"""Installed macOS arm64 JIT benchmark: install cost separated from script execution.

The installer is run on fresh staged source checkouts (no .build). Execution is then measured on
the freshly installed launcher with never-run empty/filter scripts, without any JIT preparation
command. Installation wall time is reported separately and never mixed with execution time.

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
STAGE_DIRS = ("bin", "bootstrap", "compiler", "seed", "cc", "asm0", "rt", "lib",
              "tools", "limits", "ir", "examples")
STAGE_FILES = ("zincarc",) + (("bootstrap.lock",) if (ROOT / "bootstrap.lock").is_file() else ())
EMPTY_SRC = "fn main() { return 0; }\n"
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


def stage_checkout(dest):
    dest.mkdir(parents=True, exist_ok=False)
    for name in STAGE_DIRS:
        shutil.copytree(ROOT / name, dest / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in STAGE_FILES:
        shutil.copy2(ROOT / name, dest / name)
    (dest / "tests").mkdir()
    shutil.copytree(ROOT / "tests/lib", dest / "tests/lib", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy2(ROOT / "tests/bootstrap.zcr", dest / "tests/bootstrap.zcr")
    return dest


def max_rss_from(stderr):
    matches = re.findall(rb"\s*(\d+)\s+maximum resident set size", stderr)
    must(bool(matches), "cannot parse /usr/bin/time -l output", stderr[-1000:])
    return int(matches[-1]) / (1024.0 * 1024.0)


def install_once(work, index):
    copy = stage_checkout(work / ("install-%d" % index))
    t0 = time.perf_counter_ns()
    r = subprocess.run(["/usr/bin/time", "-l", sys.executable, "-I", "-B",
                        "tools/bootstrap.py", "--install"],
                       cwd=copy, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=300)
    elapsed = (time.perf_counter_ns() - t0) / 1e6
    must(r.returncode == 0, "source installation failed", (r.returncode, r.stdout[-1000:], r.stderr[-2000:]))
    for name in ("jitc.macos-aarch64", "jit_runner.macos-aarch64", "jit-tools.json"):
        must((copy / ".build" / name).is_file(), "installer did not write .build/" + name)
    return copy, elapsed, max_rss_from(r.stderr)


def run_timing(argv, cwd, data, env=None):
    t0 = time.perf_counter_ns()
    p = subprocess.Popen(argv, cwd=cwd, env=env,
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


def run_rss(argv, cwd, data, env=None):
    r = subprocess.run(["/usr/bin/time", "-l", *argv], cwd=cwd, env=env,
                       input=data if data is not None else b"",
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
    if data is None:
        must(r.returncode == 0 and r.stdout == b"", "RSS empty command failed", (argv, r.returncode, r.stdout, r.stderr[-500:]))
    else:
        must(r.returncode == 0 and r.stdout == data, "RSS filter command failed", (argv, r.returncode, len(r.stdout), r.stderr[-500:]))
    return max_rss_from(r.stderr)


def main():
    if platform.system() != "Darwin" or platform.machine() != "arm64":
        print("SKIP: installed JIT benchmark runs only on macOS arm64")
        return 0
    repeats = int(os.environ.get("JIT_BENCH_REPEATS", "15"))
    install_repeats = int(os.environ.get("JIT_BENCH_INSTALL_REPEATS", "3"))
    with tempfile.TemporaryDirectory(prefix="zincar-installed-bench-") as d:
        work = pathlib.Path(d)
        install_times = []
        install_rss = []
        installed = None
        for i in range(install_repeats):
            copy, elapsed, rss = install_once(work, i)
            install_times.append(elapsed)
            install_rss.append(rss)
            if installed is not None:
                shutil.rmtree(installed, ignore_errors=True)
            installed = copy
        cli = installed / "bin/zincar"

        exec_dir = work / "exec"
        exec_dir.mkdir()
        (exec_dir / "empty.zcr").write_text(EMPTY_SRC)
        (exec_dir / "filter.zcr").write_text(FILTER_SRC)
        data = b"the quick brown fox jumps over the lazy dog\n" * 24

        # Native baseline: build once with the installed compiler/assembler, then execute directly.
        native_dir = work / "native"
        native_dir.mkdir()
        for name in ("empty.zcr", "filter.zcr"):
            r = subprocess.run([str(cli), "build", "./" + name, "-o", str(native_dir / name[:-4])],
                               cwd=exec_dir, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
            must(r.returncode == 0, "native baseline build failed", r)

        cases = [("empty script", "empty.zcr", None),
                 ("small stdin filter (1024 B)", "filter.zcr", data)]
        modes = {
            "installed-jit": lambda name: [
                str(cli), "run", "./" + name,
            ],
            "native-built": lambda name: [str(native_dir / name[:-4])],
        }
        mode_env = {
            "installed-jit": {**os.environ, "ZINCAR_NO_NATIVE_DISPATCH": "1"},
            "native-built": None,
        }
        results = {}
        for mode in modes:
            for case_name, _, _ in cases:
                results[(mode, case_name)] = {"first": [], "total": [], "rss": []}

        for rnd in range(repeats):
            order = list(modes)
            if rnd % 2 == 1:
                order.reverse()
            for mode in order:
                for case_name, name, case_data in (cases if rnd % 2 == 0 else list(reversed(cases))):
                    argv = modes[mode](name)
                    first, total = run_timing(argv, exec_dir, case_data, env=mode_env[mode])
                    if first is not None:
                        results[(mode, case_name)]["first"].append(first)
                    results[(mode, case_name)]["total"].append(total)
        rss_rounds = min(repeats, max(5, repeats // 2))
        for rnd in range(rss_rounds):
            order = list(modes)
            if rnd % 2 == 1:
                order.reverse()
            for mode in order:
                for case_name, name, case_data in (cases if rnd % 2 == 0 else list(reversed(cases))):
                    results[(mode, case_name)]["rss"].append(
                        run_rss(modes[mode](name), exec_dir, case_data, env=mode_env[mode]))

    print("RSS = /usr/bin/time -l maximum resident set size: single-process maximum across the"
          " process tree, not the sum of simultaneously live processes.")
    print()
    print("## Installation (fresh staged source checkout; separate from execution)")
    print("| Install runs | Wall time median (ms) | Wall time range (ms) | Peak RSS (MiB, single-process max) |")
    print("| ---: | ---: | ---: | ---: |")
    print("| %d | %.0f | %.0f-%.0f | %.1f |" % (
        install_repeats, statistics.median(install_times), min(install_times), max(install_times),
        statistics.median(install_rss)))
    print()
    print("## Execution (freshly installed launcher; never-run scripts; no prepare/warm step)")
    print("| Mode | Case | First output (ms) | Total (ms) | Peak RSS (MiB, single-process max) |")
    print("| --- | --- | ---: | ---: | ---: |")
    labels = {
        "installed-jit": "installed zincar run (single-file JIT)",
        "native-built": "native baseline (built executable)",
    }
    for mode in ("installed-jit", "native-built"):
        for case_name, _, _ in cases:
            r = results[(mode, case_name)]
            first = "-" if not r["first"] else "%.2f" % statistics.median(r["first"])
            print("| %s | %s | %s | %.2f | %.1f |" % (
                labels[mode], case_name, first, statistics.median(r["total"]),
                statistics.median(r["rss"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
