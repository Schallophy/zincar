#!/usr/bin/env python3
"""Unified C vs Zincar benchmark for the converted xxHash scalar subset.

Same input buffer, same entry API, same iteration count:
  C:      clang-18 -O2
  Zincar: ./bin/zincar build --opt
Reports XXH32 and XXH64 separately: wall time, throughput, peak RSS, binary
size, compile time and a correctness checksum. Wall time is measured with a
high-resolution timer; peak RSS is read from /usr/bin/time (%M, KiB).
"""

import os
import subprocess
import sys
import tempfile
import time
import shutil

HERE = os.path.dirname(os.path.abspath(__file__))
VENDOR = os.path.abspath(os.path.join(HERE, ".."))
ROOT = os.path.abspath(os.path.join(VENDOR, "..", ".."))
ZINCAR = os.environ.get("ZINCAR", os.path.join(ROOT, "bin/zincar"))
CLANG = os.environ.get("CLANG", "/usr/bin/clang-18")
ITERS = sys.argv[1] if len(sys.argv) > 1 else "20000"
LEN = sys.argv[2] if len(sys.argv) > 2 else "65536"
REPS = int(os.environ.get("BENCH_REPS", "3"))
ZBACKEND = os.environ.get("ZINCAR_BACKEND", "native")
TIME_BIN = "/usr/bin/time"


def ms_between(a, b):
    return (b - a) * 1000.0


def run_timed(cmd, out_path):
    t0 = time.perf_counter()
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    t1 = time.perf_counter()
    if p.returncode != 0:
        sys.stderr.write(p.stdout)
        raise SystemExit("command failed: %s" % " ".join(cmd))
    return t1 - t0, p.stdout.strip()


def run_with_rss(cmd):
    """Return (wall_seconds, peak_rss_kb, stdout) using /usr/bin/time for RSS."""
    tf = tempfile.NamedTemporaryFile(prefix="rss-", delete=False)
    tf_path = tf.name
    tf.close()
    try:
        t0 = time.perf_counter()
        p = subprocess.run([TIME_BIN, "-f", "%M", "-o", tf_path] + cmd,
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        t1 = time.perf_counter()
        if p.returncode != 0:
            sys.stderr.write(p.stderr)
            raise SystemExit("run failed: %s" % " ".join(cmd))
        with open(tf_path) as f:
            rss = int(f.read().strip() or "0")
        return t1 - t0, rss, p.stdout.strip()
    finally:
        try:
            os.unlink(tf_path)
        except OSError:
            pass


def main():
    tmp = tempfile.mkdtemp(prefix="xxhash-bench-")
    try:
        # C reference build
        t0 = time.perf_counter()
        p = subprocess.run([
            CLANG, "-O2", "-std=c99", "-DXXH_NO_XXH3", "-DXXH_NO_STREAM",
            "-DXXH_FORCE_MEMORY_ACCESS=0", "-DXXH_CPU_LITTLE_ENDIAN=1",
            "-DNO_CLANG_BUILTIN", "-I" + os.path.join(VENDOR, "upstream"),
            os.path.join(HERE, "perf_ref.c"), os.path.join(VENDOR, "upstream", "xxhash.c"),
            "-o", os.path.join(tmp, "perf_c")], stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True)
        t1 = time.perf_counter()
        if p.returncode != 0:
            sys.stderr.write(p.stdout)
            raise SystemExit("C reference build failed")
        c_compile_ms = ms_between(t0, t1)

        # Zincar converted module build
        shutil.copyfile(os.path.join(VENDOR, "src", "xxhash.zcr"),
                        os.path.join(tmp, "xxhash.zcr"))
        with open(os.path.join(HERE, "perf_zincar.zcr.in")) as f:
            zsrc = f.read().replace("@ROOT@", ROOT)
        zpath = os.path.join(tmp, "perf_zincar.zcr")
        with open(zpath, "w") as f:
            f.write(zsrc)
        t0 = time.perf_counter()
        zcmd = [ZINCAR, "build", zpath, "--target=linux-x86_64", "--opt",
                "--module-source", os.path.join(tmp, "xxhash.zcr")]
        if ZBACKEND == "llvm":
            zcmd.append("--backend=llvm")
        elif ZBACKEND != "native":
            raise SystemExit("ZINCAR_BACKEND must be native or llvm")
        zcmd += ["-o", os.path.join(tmp, "perf_z")]
        p = subprocess.run(zcmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        t1 = time.perf_counter()
        if p.returncode != 0:
            sys.stderr.write(p.stdout)
            raise SystemExit("Zincar build failed")
        z_compile_ms = ms_between(t0, t1)

        c_bin = os.path.join(tmp, "perf_c")
        z_bin = os.path.join(tmp, "perf_z")
        c_size = os.path.getsize(c_bin)
        z_size = os.path.getsize(z_bin)

        zlabel = "ZincarLLVM" if ZBACKEND == "llvm" else "Zincar"
        print("iters=%s len=%s reps=%d backend=%s" % (ITERS, LEN, REPS, ZBACKEND))
        print("compile_ms: C=%.1f Zincar=%.1f" % (c_compile_ms, z_compile_ms))
        print("binary_bytes: C=%d Zincar=%d" % (c_size, z_size))
        print("%-6s %-11s %10s %12s %12s %10s %8s" %
              ("algorithm", "language", "seconds", "MiB_per_s", "peak_rss_kb",
               "compile_ms", "checksum"))
        failed = 0
        for mode in ("32", "64"):
            c_best = None
            c_rss = 0
            c_out = ""
            for _ in range(REPS):
                sec, rss, out = run_with_rss([c_bin, mode, LEN, ITERS])
                if c_best is None or sec < c_best:
                    c_best = sec
                c_rss = max(c_rss, rss)
                c_out = out
            z_best = None
            z_rss = 0
            z_out = ""
            for _ in range(REPS):
                sec, rss, out = run_with_rss([z_bin, mode, LEN, ITERS])
                if z_best is None or sec < z_best:
                    z_best = sec
                z_rss = max(z_rss, rss)
                z_out = out
            if c_out != z_out:
                print("FAIL checksum XXH%s: C=%s Zincar=%s" % (mode, c_out, z_out))
                failed += 1
                continue
            total_bytes = int(LEN) * int(ITERS)
            c_thr = (total_bytes / (1024.0 * 1024.0)) / max(c_best, 1e-9)
            z_thr = (total_bytes / (1024.0 * 1024.0)) / max(z_best, 1e-9)
            print("XXH%-3s %-11s %10.4f %12.1f %12d %10.1f  %s" %
                  (mode, "C", c_best, c_thr, c_rss, c_compile_ms, c_out))
            print("XXH%-3s %-11s %10.4f %12.1f %12d %10.1f  %s" %
                  (mode, zlabel, z_best, z_thr, z_rss, z_compile_ms, z_out))
        return 1 if failed else 0
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
