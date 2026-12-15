#!/usr/bin/env python3
"""Paired Linux runtime benchmark; takes already-built executables."""
import argparse
import json
from pathlib import Path
import platform
import random
import statistics
import subprocess
import time


RSS_PROBE = r"""
#define _DEFAULT_SOURCE
#include <fcntl.h>
#include <stdio.h>
#include <sys/resource.h>
#include <sys/wait.h>
#include <unistd.h>
int main(int argc, char **argv) {
    if (argc != 3) return 2;
    pid_t child = fork();
    if (child < 0) return 2;
    if (child == 0) {
        int fd = open("/dev/null", O_WRONLY);
        if (fd < 0 || dup2(fd, STDOUT_FILENO) < 0 ||
            dup2(fd, STDERR_FILENO) < 0) _exit(126);
        close(fd);
        execl(argv[1], argv[1], "-c", argv[2], (char *)0);
        _exit(127);
    }
    int status;
    struct rusage usage;
    if (wait4(child, &status, 0, &usage) != child || !WIFEXITED(status) ||
        WEXITSTATUS(status)) return 1;
    printf("%ld\n", usage.ru_maxrss);
    return 0;
}
"""


def peak_kib(probe, exe, path):
    return int(subprocess.check_output([probe, exe, str(path)]))


def sample(exe, path, expected):
    t = time.perf_counter_ns()
    out = subprocess.run([exe, "-c", str(path)], capture_output=True, check=True)
    ms = (time.perf_counter_ns() - t) / 1e6
    if out.stdout != expected or out.stderr:
        raise RuntimeError(f"Unexpected output from {exe}")
    return ms


def main():
    import tempfile
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("default", type=Path)
    p.add_argument("opt", type=Path)
    p.add_argument("--pairs", type=int, default=40)
    a = p.parse_args()
    if platform.system() != "Linux" or a.pairs < 1:
        p.error("requires Linux and a positive pair count")
    exes = [str(x.resolve()) for x in (a.default, a.opt)]
    print("default/opt bytes:", *(Path(x).stat().st_size for x in exes))
    rng = random.Random(1783)
    with tempfile.TemporaryDirectory() as d:
        probe = str(Path(d) / "rss")
        subprocess.run(["cc", "-O2", "-x", "c", "-", "-o", probe], check=True,
                       input=RSS_PROBE.encode())
        for name, value in (("startup-heavy", {"value": 42}),
                            ("parse+output-heavy", [{"n": i, "s": "example-" + str(i)}
                                                     for i in range(8000)])):
            path = Path(d) / "input.json"
            expected = json.dumps(value, separators=(",", ":")).encode() + b"\n"
            path.write_bytes(expected)
            for exe in exes:
                for _ in range(3):
                    sample(exe, path, expected)
            pairs = []
            orders = [i % 2 for i in range(a.pairs)]
            rng.shuffle(orders)
            for first in orders:
                measured = [0, 0]
                for j in (first, 1 - first):
                    measured[j] = sample(exes[j], path, expected)
                pairs.append(measured)
            print(f"{name} ({len(expected)} bytes, {a.pairs} pairs)")
            for label, exe, times in zip(("default", "--opt"), exes, zip(*pairs)):
                rss = [peak_kib(probe, exe, path) for _ in range(5)]
                print(f"  {label}: {statistics.median(times):.3f} ms "
                      f"[{min(times):.3f}, {max(times):.3f}], peak RSS "
                      f"{statistics.median(rss):.0f} KiB [{min(rss)}, {max(rss)}]")
            ratio = statistics.median(new / old for old, new in pairs)
            print(f"  paired median change: {(ratio - 1) * 100:+.1f}%")


if __name__ == "__main__":
    main()
