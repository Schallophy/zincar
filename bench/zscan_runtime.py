#!/usr/bin/env python3
"""Benchmark real metadata and content searches on warm Linux files."""
import argparse
from pathlib import Path
import platform
import random
import statistics
import subprocess
import sys
from tempfile import TemporaryDirectory
import time

# -I omits the script directory from sys.path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from zjq_runtime import RSS_PROBE


def fixture(root):
    names = []
    marker = b"zscan-benchmark-needle\n"
    for i in range(32):
        folder = root / f"group-{i:02d}" / "nested"
        folder.mkdir(parents=True)
        for j in reversed(range(32)):
            path = folder / f"record-{j:02d}.txt"
            path.write_bytes(b"x" * (32768 - len(marker)) +
                             (marker if j % 8 == 0 else b"x" * len(marker)))
            names.append((path.relative_to(root).as_posix(), j % 8 == 0))
        (folder / "ignored.bin").write_bytes(marker)
    return names


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("default", type=Path)
    p.add_argument("opt", type=Path)
    p.add_argument("--pairs", type=int, default=40)
    a = p.parse_args()
    if platform.system() != "Linux" or a.pairs < 2:
        p.error("requires Linux and at least two pairs")
    exes = [str(x.resolve()) for x in (a.default, a.opt)]
    print("default/opt bytes:", *(Path(x).stat().st_size for x in exes))
    rng = random.Random(6165)
    with TemporaryDirectory(prefix="zscan-bench-") as d:
        root = Path(d) / "fixture"
        names = fixture(root)
        probe = str(Path(d) / "rss")
        subprocess.run(["cc", "-O2", "-x", "c", "-", "-o", probe],
                       input=RSS_PROBE.encode(), check=True)
        for label, needle in (("metadata", ""), ("content", "zscan-benchmark-needle")):
            expected = ("\n".join(sorted(n for n, match in names if not needle or match))
                        + "\n").encode()

            def sample(exe):
                t = time.perf_counter_ns()
                out = subprocess.run([exe, needle, root], capture_output=True, timeout=30)
                ms = (time.perf_counter_ns() - t) / 1e6
                if (out.returncode, out.stdout, out.stderr) != (0, expected, b""):
                    raise RuntimeError(f"{label}: wrong output from {exe}")
                return ms

            for exe in exes:
                for _ in range(3):
                    sample(exe)
            orders = [i % 2 for i in range(a.pairs)]
            rng.shuffle(orders)
            pairs = []
            for first in orders:
                pair = [0, 0]
                for j in (first, 1 - first):
                    pair[j] = sample(exes[j])
                pairs.append(pair)
            print(f"{label} ({len(expected.splitlines())} matches, {len(pairs)} pairs)")
            for mode, exe, times in zip(("default", "--opt"), exes, zip(*pairs)):
                rss = [int(subprocess.check_output([probe, exe, needle, root], timeout=30))
                       for _ in range(5)]
                print(f"  {mode}: {statistics.median(times):.3f} ms "
                      f"[{min(times):.3f}, {max(times):.3f}], peak RSS "
                      f"{statistics.median(rss):.0f} KiB [{min(rss)}, {max(rss)}]")
            change = statistics.median(y / x for x, y in pairs) - 1
            print(f"  paired median change: {change * 100:+.1f}%")


if __name__ == "__main__":
    main()
