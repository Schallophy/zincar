#!/usr/bin/env python3
"""Measure Zincar's native edit-to-executable loop; assert output/cache correctness."""

import argparse
import os
from pathlib import Path
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "bench/fixtures/compile-feedback"
TARGETS = {
    ("Linux", "x86_64"): "linux-x86_64",
    ("Darwin", "arm64"): "macos-aarch64",
}
BASE_STATUS = 42
# Each edit is applied to the original kernel file, never to the previous edit.
EDITS = (
    ("private body", b"return 10;", b"return 11;", 43),
    ("public signature", b"pub fn marker() i64", b"pub fn marker() i32", 42),
    ("public generic body", b"T { return left; }", b"T { return right; }", 43),
)


def checked(argv, cwd, *, output_status=0):
    result = subprocess.run(
        argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=600,
    )
    if result.returncode != output_status:
        raise RuntimeError(f"{argv!r}: exit {result.returncode}, wanted {output_status}"
                           f"\nstdout: {result.stdout!r}\nstderr: {result.stderr!r}")
    return result


def app_sources(dest, source=FIXTURE):
    shutil.copytree(source, dest)
    return dest


def build_args(driver, target, output, flags, entry="main.zcr", app=None):
    args = [driver, "build", entry, f"--target={target}", "--safe", *flags]
    if app is not None:
        for name in ("bridge.zcr", "kernel.zcr"):
            args += ["--module-source", str((app / name).resolve())]
    return [*args, "-o", output]


def build(driver, target, app, output, flags, cwd=None):
    entry = app / "main.zcr" if cwd else "main.zcr"
    args = build_args(driver, target, output, flags, entry=entry, app=app)
    start = time.perf_counter_ns()
    checked(args, cwd or app)
    return (time.perf_counter_ns() - start) / 1e6


def product(output):
    stat = output.stat()
    receipt = output.with_name(output.name + ".mkexe")
    return ((stat.st_ino, stat.st_mtime_ns), output.read_bytes(),
            receipt.read_bytes() if receipt.is_file() else None)


def verify(output, app, status):
    result = checked([output], app, output_status=status)
    if result.stdout or result.stderr:
        raise RuntimeError(f"unexpected workload output: {result.stdout!r}, {result.stderr!r}")


def replace_bytes(path, before, after):
    original = path.read_bytes()
    if original.count(before) != 1:
        raise RuntimeError(f"fixture edit must match exactly once: {before!r}")
    stat = path.stat()
    path.write_bytes(original.replace(before, after))
    os.utime(path, ns=(stat.st_atime_ns, stat.st_mtime_ns))
    if path.stat().st_mtime_ns != stat.st_mtime_ns:
        raise RuntimeError("fixture edit failed to preserve the source mtime")


def measure_round(driver, target, app, flags):
    output = app / "program"
    kernel = app / "kernel.zcr"
    samples = {"clean output, tools ready": build(driver, target, app, output, flags)}
    clean = product(output)
    verify(output, app, BASE_STATUS)
    samples["warm, no edit"] = build(driver, target, app, output, flags)
    rebuilt = product(output)
    if rebuilt[1] != clean[1]:
        raise RuntimeError("no-change rebuild changed the executable bytes")
    verify(output, app, BASE_STATUS)
    clean = rebuilt
    for label, before, after, status in EDITS:
        replace_bytes(kernel, before, after)
        samples[label] = build(driver, target, app, output, flags)
        changed = product(output)
        if changed[0] == clean[0] or changed[1] == clean[1]:
            raise RuntimeError(f"{label}: edited dependency did not replace the executable")
        verify(output, app, status)
        if status != BASE_STATUS and changed[1] == clean[1]:
            raise RuntimeError(f"{label}: changed behavior with byte-identical executable")
        # Restore and rebuild outside the measured window. This also detects
        # non-deterministic code bytes and avoids comparing compounded changes.
        replace_bytes(kernel, after, before)
        build(driver, target, app, output, flags)
        restored = product(output)
        if restored[1] != clean[1] or restored[0] == changed[0]:
            raise RuntimeError(f"{label}: failed to reconstruct identical baseline executable")
        verify(output, app, BASE_STATUS)
        clean = restored

    # An incompatible signature must be noticed through the transitive import
    # rather than running a stale successful build. It must not destroy it either.
    before, after = b"pub fn marker()", b"pub fn marker(required: i64)"
    replace_bytes(kernel, before, after)
    failed = checked(build_args(driver, target, output, flags, app=app), app, output_status=1)
    if b"requires 1 arguments, but 0 were provided" not in failed.stderr:
        raise RuntimeError(f"unexpected diagnostic after breaking signature edit: {failed.stderr!r}")
    if product(output) != clean:
        raise RuntimeError("failed build replaced its last usable artifact or cache record")
    replace_bytes(kernel, after, before)
    return samples


def measure_cold(ref, target, scratch, flags):
    # No tool or output cache; archive/setup and artifact checks are untimed.
    archive = scratch / "source.tar"
    src = scratch / "source"
    src.mkdir()
    checked(["git", "archive", "--format=tar", f"--output={archive}", ref], ROOT)
    checked(["tar", "-xf", archive, "-C", src], scratch)
    if (src / ".build").exists() or (src / ".cache").exists():
        raise RuntimeError("source snapshot contains build caches")
    app = app_sources(scratch / "app", src / FIXTURE.relative_to(ROOT))
    output = app / "program"
    ms = build(src / "bin/zincar", target, app, output, flags, cwd=src)
    product(output)
    verify(output, app, BASE_STATUS)
    return ms


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=7, help="warm-tool samples (default 7)")
    parser.add_argument("--cold-runs", type=int, default=0,
                        help="additional tool-cold Git-snapshot samples (default 0)")
    parser.add_argument("--opt", action="store_true", help="pass --opt to each checked build")
    opts = parser.parse_args()
    if opts.runs < 1 or opts.cold_runs < 0:
        parser.error("--runs must be positive and --cold-runs must be nonnegative")
    target = TARGETS.get((platform.system(), platform.machine()))
    if not target:
        parser.error("requires a native Linux x86-64 or macOS arm64 host")
    ref = checked(["git", "rev-parse", "HEAD"], ROOT).stdout.decode("ascii").strip()
    flags = ["--opt"] if opts.opt else []
    print(f"HEAD={ref} target={target} kernel={platform.release()} "
          f"python={platform.python_version()} safe=True opt={opts.opt}", flush=True)

    results = {}
    if opts.cold_runs:
        results["cold tools + clean output"] = []
        for _ in range(opts.cold_runs):
            with tempfile.TemporaryDirectory(prefix="zincar-feedback-cold-") as d:
                results["cold tools + clean output"].append(measure_cold(ref, target, Path(d), flags))
    driver = ROOT / "bin/zincar"
    with tempfile.TemporaryDirectory(prefix="zincar-feedback-") as d:
        work = Path(d).resolve()
        prep = app_sources(work / "prepare")
        build(driver, target, prep, prep / "program", flags, cwd=ROOT)
        for i in range(opts.runs):
            for label, ms in measure_round(driver, target, app_sources(work / f"run-{i}"), flags).items():
                results.setdefault(label, []).append(ms)
    for name, times in results.items():
        print(f"{name:28s} median {statistics.median(times):8.3f} ms "
              f"[{min(times):.3f}, {max(times):.3f}] n={len(times)}")
    print("PASS: exit codes, explicit-module rebuilds, same-mtime edits, byte-exact restore, failed-build preservation")


if __name__ == "__main__":
    try:
        main()
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as error:
        sys.exit(f"compile feedback: {error}")
