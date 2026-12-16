"""Compare stage 1 with a base checkout on the same POSIX machine.

Run from the candidate checkout: python3 bench/time_clock.py PATH_TO_BASE
Both checkouts provide their own compiler and standard library. Each sample
starts a fresh process, and the two binaries alternate samples.
"""
import argparse
import json
import os
from pathlib import Path
import platform
import re
import statistics
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
READ = '''import "std:time";
export "C" fn read_clock() i64 { return time::monotonic_ns(); }
'''
HARNESS = r'''
#include <stdint.h>
#include <stdio.h>
#include <time.h>
#ifdef __APPLE__
#include <mach/mach_time.h>
#endif

extern int64_t read_clock(void);

static uint64_t stamp(void) {
#ifdef __APPLE__
    return mach_absolute_time();
#else
    struct timespec value;
    if (clock_gettime(CLOCK_MONOTONIC, &value) != 0) return 0;
    return (uint64_t)value.tv_sec * 1000000000 + value.tv_nsec;
#endif
}

int main(void) {
    uint64_t start = stamp();
    int64_t first = read_clock();
    uint64_t stop = stamp();
    if (first < 0 || !start || !stop) return 1;
    double ns_per_tick = 1.0;
#ifdef __APPLE__
    mach_timebase_info_data_t timebase;
    if (mach_timebase_info(&timebase) != 0 || !timebase.denom) return 3;
    ns_per_tick = (double)timebase.numer / timebase.denom;
#endif
    uint64_t hot = stamp();
    int64_t last = first;
    for (int i = 0; i < 200000; ++i) last = read_clock();
    uint64_t end = stamp();
    if (last < first || !hot || !end) return 2;
    printf("%.3f %.3f\n", (stop - start) * ns_per_tick,
           (end - hot) * ns_per_tick / 200000);
    return 0;
}
'''
CLOCK_ONLY = '''import "std:time";
fn main() i64 {
    if (time::monotonic_ns() < 0) { return 1; }
    return 0;
}
'''
WAIT = '''import "std:time";
fn main() i64 {
    if (time::monotonic_ns() < 0) { return 1; }
    if (time::sleep_for(time::duration_ms(1)) < 0) { return 1; }
    return 0;
}
'''


def build_clock(checkout, work, target, backend):
    source = work / "read.zcr"
    source.write_text(READ)
    harness = work / "bench.c"
    harness.write_text(HARNESS)
    assembly = work / ("read.ll" if backend == "llvm" else "read.s")
    with assembly.open("wb") as out:
        subprocess.run([checkout / "bin/zincar", "emit-c-abi", source,
                        "--target=" + target, "--backend=" + backend, "--safe", "--opt"],
                       cwd=checkout, stdout=out, check=True)
    binary = work / "clock"
    cc = os.environ.get("CC", "clang" if backend == "llvm" else "cc")
    flags = ["-no-pie"] if target == "linux-x86_64" else []
    subprocess.run([cc, "-O2", *flags, harness, assembly, "-o", binary], check=True)
    return binary


def standalone_size(checkout, work, text, backend):
    source = work / "size.zcr"
    source.write_text(text)
    binary = work / "size"
    subprocess.run([checkout / "bin/zincar", "build", source, "--safe", "--opt",
                    "--backend=" + backend, "-o", binary],
                   cwd=checkout, stdout=subprocess.DEVNULL, check=True)
    result = {"file_bytes": binary.stat().st_size}
    if sys.platform == "darwin":
        sections = subprocess.check_output(["size", "-m", binary], text=True)
        result["text_bytes"] = int(re.search(r"Section __text: (\d+)", sections)[1])
    else:
        # Zincar's standalone ELF can omit section headers. Measure the
        # file-backed extent of each executable load segment for both builds.
        data = binary.read_bytes()
        phoff, = struct.unpack_from("<Q", data, 32)
        phsize, phnum = struct.unpack_from("<HH", data, 54)
        result["executable_segment_bytes"] = sum(
            filesz
            for kind, flags, _, _, _, filesz in
            (struct.unpack_from("<IIQQQQ", data, phoff + i * phsize) for i in range(phnum))
            if kind == 1 and flags & 1)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("base", type=Path)
    parser.add_argument("--samples", type=int, default=31)
    parser.add_argument("--backend", choices=("native", "llvm"), default="native")
    args = parser.parse_args()
    if args.samples < 1:
        parser.error("--samples must be positive")
    target = {("Darwin", "arm64"): "macos-aarch64",
              ("Linux", "x86_64"): "linux-x86_64"}.get((platform.system(), platform.machine()))
    if target is None:
        parser.error("requires macOS arm64 or Linux x86-64")
    (ROOT / ".build").mkdir(exist_ok=True)
    checkouts = (args.base.resolve(), ROOT)
    with TemporaryDirectory(prefix="clock-bench-", dir=ROOT / ".build") as temp:
        dirs = [Path(temp) / name for name in ("base", "candidate")]
        for work in dirs:
            work.mkdir()
        binaries = [build_clock(c, w, target, args.backend) for c, w in zip(checkouts, dirs)]
        samples = [[], []]
        for sample in range(args.samples):
            order = (0, 1) if sample % 2 == 0 else (1, 0)
            for i in order:
                output = subprocess.check_output([binaries[i]], text=True)
                samples[i].append(tuple(map(float, output.split())))

        result = {"platform": platform.platform(), "target": target,
                  "backend": args.backend, "processes_per_revision": args.samples}
        for i, name in enumerate(("base", "candidate")):
            cold, hot = zip(*samples[i])
            result[name] = {
                "first_call_median_ns": statistics.median(cold),
                "hot_read_median_ns": statistics.median(hot),
                "clock_only": standalone_size(checkouts[i], dirs[i], CLOCK_ONLY, args.backend),
            }
        result["candidate"]["with_wait"] = standalone_size(ROOT, dirs[1], WAIT, args.backend)
        print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
