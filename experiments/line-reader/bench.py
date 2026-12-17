"""Measure equal reader workloads with prebuilt --safe --opt CLI pairs."""
import argparse
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time


def measure(exe, args, source, sink):
    with source.open('rb') as stream:
        start = time.perf_counter()
        subprocess.run([exe, *args], stdin=stream, stdout=sink, check=True)
        return time.perf_counter() - start


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('before', type=Path, help='directory of baseline binaries')
    parser.add_argument('after', type=Path, help='directory of migrated binaries')
    parser.add_argument("--short-only", action="store_true", help="measure only 64-byte records")
    args = parser.parse_args()
    roots = (args.before.resolve(), args.after.resolve())
    workloads = (('64-byte LF', 64, 1 << 20), ('96-KiB LF', 96 * 1024, 768))
    if args.short_only:
        workloads = workloads[:1]
    tools = (('line-filter', ('keep', '-')), ('jsonl-transform', ('--frame-only',)))
    with tempfile.TemporaryDirectory(prefix='line-reader-bench-') as raw, open(os.devnull, 'wb') as sink:
        source = Path(raw) / 'records'
        for label, length, count in workloads:
            record = b'keep' + b'x' * (length - 5) + b'\n'
            with source.open('wb') as stream:
                for _ in range(count // 64):
                    stream.write(record * 64)
            total_mib = source.stat().st_size / (1 << 20)
            for tool, flags in tools:
                exes = tuple(root / tool for root in roots)
                times = ([], [])
                for exe in exes:
                    measure(exe, flags, source, sink)  # warm-up
                for run in range(5):
                    for index in (run % 2, 1 - run % 2):
                        times[index].append(measure(exes[index], flags, source, sink))
                before, after = (total_mib / statistics.median(samples) for samples in times)
                print(f'{tool:16s} {label:12s} {total_mib:3.0f} MiB  '
                      f'{before:6.1f} -> {after:6.1f} MiB/s ({after / before - 1:+.1%})', flush=True)


if __name__ == '__main__':
    main()
