"""Pair serial and two-process interpretation on the same compiler and runner."""
import argparse
from pathlib import Path
import statistics
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]


def measure(compiler, pairs):
    serial, parallel = [], []
    expected = None
    for pair in range(pairs):
        for label, workers, times in (("serial", 1, serial), ("parallel", 2, parallel))[::(-1 if pair % 2 else 1)]:
            start = perf_counter()
            child = subprocess.run([sys.executable, "-I", "-B", "tests/growing_line_reader.py",
                                    str(compiler), "--workers", str(workers)],
                                   cwd=ROOT, capture_output=True, timeout=240)
            seconds = perf_counter() - start
            if (child.returncode or child.stderr
                    or not child.stdout.startswith(b"growing IR PASS: warm reserve/loop")
                    or b"growing IR PASS: EINTR, split CRLF" not in child.stdout):
                raise AssertionError((label, child.returncode, child.stdout, child.stderr))
            if expected is None:
                expected = child.stdout
            elif child.stdout != expected:
                raise AssertionError((label, "unequal allocation or fault transcript"))
            print(f"GROWING IR A/B pair={pair+1} mode={label} seconds={seconds:.3f}", flush=True)
            times.append(seconds)
    print(expected.decode("ascii"), end="")
    midpoint = statistics.median(a-b for a, b in zip(serial, parallel))
    print(f"GROWING IR A/B PASS serial={statistics.median(serial):.3f}s "
          f"parallel={statistics.median(parallel):.3f}s paired-savings={midpoint:.3f}s", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("compiler", type=Path)
    parser.add_argument("--pairs", type=int, choices=(1, 2, 3), default=3)
    args = parser.parse_args()
    measure(args.compiler.resolve(strict=True), args.pairs)


if __name__ == "__main__":
    main()
