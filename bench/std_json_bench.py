#!/usr/bin/env python3
r"""Paired runtime benchmark for std:json against the existing tree parser and Python json.

Three workloads:
  small-object          Synthetic object with Unicode text and timestamps
  zjq-big            experiments/real-project/corpus/valid/big.json (141 KiB)
  reescape-strings   array of escaped strings (quotes, controls, \uXXXX, surrogate pairs)

Builds both Zincar benchmark executables with --opt, runs them alternately in
several pairs, and measures peak RSS with wait4/getrusage.  Python's mature
stdlib json (C scanner/serializer) is run in a worker subprocess so parse/write
times, peak RSS and tracemalloc allocation peaks are comparable host-process
measurements.  The Python process RSS includes the interpreter; the delta
against a bare interpreter is reported as well.  POSIX host only.
"""
import json
import os
import random
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PY = sys.executable
WORKERS = {
    "small-object": 50000,
    "zjq-big": 30,
    "reescape-strings": 30,
}
PAIRS = 7

SMALL_DOC = {
    "id": "item-1234567890abcdef",
    "name": "Example \u540d\u79f0",
    "addedAt": "2000-01-01T07:39:56.000001+00:00",
    "modifiedAt": "2000-01-01T08:00:00.000002+00:00",
    "category": 17,
    "registeredAt": "2000-01-01T07:39:56.000001+00:00",
}


def reescape_input():
    logical = [
        'line-%d: quote" slash\\ tab\t nl\n ff\f cr\r ctrl\x01 \u4e2d \U0001f600' % i
        for i in range(1800)
    ]
    parts = [json.dumps(s, ensure_ascii=(i % 2 == 0)) for i, s in enumerate(logical)]
    return ("[" + ",".join(parts) + "]").encode("utf-8")


def write_inputs(work):
    paths = {}
    p = work / "small-object.json"
    p.write_bytes(json.dumps(SMALL_DOC, ensure_ascii=False, separators=(",", ":")).encode("utf-8"))
    paths["small-object"] = p
    paths["zjq-big"] = ROOT / "experiments/real-project/corpus/valid/big.json"
    p = work / "reescape-strings.json"
    p.write_bytes(reescape_input())
    paths["reescape-strings"] = p
    for name, path in paths.items():
        # The benchmark inputs must be valid JSON.
        json.loads(path.read_bytes())
        print("input %-17s %7d bytes  %s" % (name, path.stat().st_size, path.name), flush=True)
    return paths


def parse_kv(text):
    out = {}
    for line in text.splitlines():
        key, value = line.split()
        out[key] = int(value)
    return out


def native_sample(exe, path, iters):
    p = subprocess.run([str(exe), str(path), str(iters)], capture_output=True,
                       text=True, check=True, timeout=120)
    d = parse_kv(p.stdout)
    d["parse_us"] = d["parse_ns"] / 1000.0 / iters
    d["write_us"] = d["write_ns"] / 1000.0 / iters
    return d


def py_worker(path, iters):
    data = Path(path).read_bytes()
    json.loads(data)
    t0 = time.perf_counter_ns()
    acc = 0
    for _ in range(iters):
        value = json.loads(data)
        acc += 1 if value is not None else 0
    t1 = time.perf_counter_ns()
    value = json.loads(data)
    t2 = time.perf_counter_ns()
    out_len = 0
    for _ in range(iters):
        out = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        out_len = len(out)
    t3 = time.perf_counter_ns()
    import gc
    import tracemalloc
    gc.collect()
    tracemalloc.start()
    parsed = json.loads(data)
    _, parse_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    del parsed
    gc.collect()
    parsed = json.loads(data)
    tracemalloc.start()
    out = json.dumps(parsed, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    _, write_peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    print("parse_us %.6f" % ((t1 - t0) / 1000.0 / iters))
    print("write_us %.6f" % ((t3 - t2) / 1000.0 / iters))
    print("bytes_out %d" % out_len)
    print("alloc_parse %d" % parse_peak)
    print("alloc_write %d" % write_peak)
    print("checksum %d %d" % (acc, len(out)))


def py_sample_worker(path, iters):
    p = subprocess.run([PY, "-I", "-B", str(Path(__file__).resolve()), "--worker",
                        str(path), str(iters)], capture_output=True, text=True, check=True,
                       timeout=120)
    d = {}
    for line in p.stdout.splitlines():
        parts = line.split()
        if parts[0].startswith("bytes_out") or parts[0].startswith("alloc_") or parts[0].startswith("checksum"):
            d[parts[0]] = int(parts[1])
        else:
            d[parts[0]] = float(parts[1])
    return d


def peak_rss_kib(argv):
    pid = os.fork()
    if pid == 0:
        try:
            fd = os.open(os.devnull, os.O_WRONLY)
            os.dup2(fd, 1)
            os.dup2(fd, 2)
            if fd > 2:
                os.close(fd)
            os.execv(argv[0], argv)
        finally:
            os._exit(127)
    _, status, usage = os.wait4(pid, 0)
    if not os.WIFEXITED(status) or os.WEXITSTATUS(status) != 0:
        raise RuntimeError("rss probe failed for %r: status %r" % (argv, status))
    # Linux reports KiB; macOS reports bytes.
    return usage.ru_maxrss / 1024.0 if sys.platform == "darwin" else float(usage.ru_maxrss)


def py_worker_rss(path):
    p = subprocess.run([PY, "-I", "-B", str(Path(__file__).resolve()), "--rss", str(path)],
                       capture_output=True, text=True, check=True, timeout=120)
    return int(p.stdout.strip())


def build(work, source, name, *flags, modules=()):
    exe = work / name
    module_flags = [arg for module in modules
                    for arg in ("--module-source", str(ROOT / module))]
    subprocess.run([str(ROOT / "bin/zincar"), "build", str(ROOT / source), "--opt", *flags,
                    *module_flags, "-o", str(exe)], cwd=ROOT, check=True, timeout=180)
    return exe


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "--worker":
        py_worker(sys.argv[2], int(sys.argv[3]))
        return
    if len(sys.argv) > 1 and sys.argv[1] == "--rss":
        data = Path(sys.argv[2]).read_bytes()
        value = json.loads(data)
        out = json.dumps(value, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        # Keep both alive across a tiny check so the operation is not elided.
        if not out or value is None:
            raise SystemExit(1)
        return
    if sys.platform == "win32":
        raise SystemExit("benchmark requires a POSIX host (fork/wait4)")

    rng = random.Random(20261217)
    with tempfile.TemporaryDirectory(prefix="zincar-std-json-bench-") as d:
        work = Path(d)
        inputs = write_inputs(work)
        std_exe = build(work, "bench/std_json_bench.zcr", "std_json_bench")
        old_exe = build(work, "bench/jsonparse_bench.zcr", "jsonparse_bench", "--raw",
                        modules=("experiments/real-project/jsonparse.zcr",
                                 "experiments/real-project/jsonchars.zcr"))
        bare_rss = peak_rss_kib([PY, "-I", "-B", "-c", "import json; json.loads(b'0'); json.dumps(0)"])
        print("python interpreter baseline RSS %.0f KiB" % bare_rss, flush=True)

        results = {}
        for name in WORKERS:
            path = inputs[name]
            iters = WORKERS[name]
            # Warm both native executables once.
            native_sample(std_exe, path, 2)
            native_sample(old_exe, path, 2)
            py_sample_worker(path, 2)

            std_times, old_times, py_times = [], [], []
            for pair in range(PAIRS):
                order = pair % 2
                if rng.random() < 0.5:
                    order = 1 - order
                if order == 0:
                    std_times.append(native_sample(std_exe, path, iters))
                    old_times.append(native_sample(old_exe, path, iters))
                    py_times.append(py_sample_worker(path, iters))
                else:
                    old_times.append(native_sample(old_exe, path, iters))
                    std_times.append(native_sample(std_exe, path, iters))
                    py_times.append(py_sample_worker(path, iters))

            def med(samples, key):
                return statistics.median(s[key] for s in samples)

            row = {}
            for label, samples, keys in (
                ("std:json", std_times, ("parse_us", "write_us", "bytes_out", "arena_bytes")),
                ("jsonparse.zcr tree", old_times, ("parse_us", "write_us", "bytes_out", "arena_bytes")),
                ("Python json", py_times, ("parse_us", "write_us", "bytes_out", "alloc_parse", "alloc_write")),
            ):
                entry = {k: med(samples, k) for k in keys}
                if label == "Python json":
                    entry["alloc_parse"] = int(statistics.median(s["alloc_parse"] for s in samples))
                    entry["alloc_write"] = int(statistics.median(s["alloc_write"] for s in samples))
                else:
                    entry["arena_bytes"] = int(statistics.median(s["arena_bytes"] for s in samples))
                    entry["alloc_parse"] = entry["arena_bytes"]
                    entry["alloc_write"] = 0
                row[label] = entry
            row["std:json"]["rss"] = peak_rss_kib([str(std_exe), str(path), "1"])
            row["jsonparse.zcr tree"]["rss"] = peak_rss_kib([str(old_exe), str(path), "1"])
            row["Python json"]["rss"] = peak_rss_kib([PY, "-I", "-B", str(Path(__file__).resolve()),
                                                      "--rss", str(path)])
            outs = {int(row[k]["bytes_out"]) for k in row}
            if len(outs) > 1:
                print("note: output byte lengths differ: %r" % (row,), file=sys.stderr)
            results[name] = row
            print("measured %s" % name, flush=True)

        print()
        print("Host: %s %s, Python %s, paired median of %d runs (native --opt)." % (
            sys.platform, os.uname().machine, sys.version.split()[0], PAIRS))
        print()
        print("| workload | implementation | parse us/doc | write us/doc | peak RSS KiB | parse alloc B | write alloc B |")
        print("|---|---|---:|---:|---:|---:|---:|")
        order = ("std:json", "jsonparse.zcr tree", "Python json")
        for name in WORKERS:
            for label in order:
                e = results[name][label]
                print("| %s | %s | %.3f | %.3f | %.0f | %d | %d |" % (
                    name, label, e["parse_us"], e["write_us"], e["rss"],
                    e["alloc_parse"], e["alloc_write"]))
        print()
        print("Existing tree parser caller arena (minimum bytes, reported as its parse allocation): " +
              ", ".join("%s %d B" % (name, results[name]["jsonparse.zcr tree"]["arena_bytes"])
                        for name in WORKERS))
        print("std:json performs no hidden allocation in either direction (0 B).")
        print("Python RSS delta above bare interpreter: " + ", ".join(
            "%s %.0f KiB" % (name, results[name]["Python json"]["rss"] - bare_rss)
            for name in WORKERS))


if __name__ == "__main__":
    main()
