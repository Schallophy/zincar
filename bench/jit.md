# Single-file JIT benchmarks

This page records two separate measurements. The Linux x86-64 section is the
fresh comparison of the installed launcher (default native-driver dispatch and
forced source fallback), the standalone native single-binary driver, Node.js and
Bun. The macOS arm64 section is the original installed-JIT benchmark retained as
history and was not remeasured in this refresh.

## Linux x86-64: installed launcher, standalone native driver, Node.js and Bun

Host and versions: Ubuntu 26.04.1 LTS, Linux `7.0.0-48-generic` x86_64, Intel
Xeon E5-2650L v4 @ 1.70 GHz, 4 vCPUs, repository commit `5fd6048`, Python
3.14.4, Node.js v26.15.1, Bun 1.5.0. The standalone driver was built from that
checkout by `python3 tools/bootstrap.py --install` using
`/usr/local/bin/clang` (Ubuntu clang 22.1.2), then copied to a clean bin
directory as `zincar` (`2,726,232`-byte static ELF, SHA-256
`2b280e7a3bd67f3e812ababdff24b436f81a13e05840e6b0bde9b635f0d70ada`). It was
invoked by name with `PATH` containing only that clean bin directory and `HOME`
pointing at an empty temporary directory, from a separate workload directory;
no checkout, Python, Clang or helper file was reachable on `PATH`. The default
installed launcher was `<checkout>/bin/zincar run ./workload.zcr` with
`PATH=/usr/bin:/bin` (the launcher's `#!/usr/bin/env python3`) and the same
working directory; its valid native-driver manifest and source hash were checked
and it exec'd the installed `.build/zincar-native`. The source-fallback column
is the same command with `ZINCAR_NO_NATIVE_DISPATCH=1`, which uses the Python
launcher's installed JIT manifest validation and compiler/assembler
subprocesses. Node.js and Bun ran the mirrored `.js` files by absolute
executable path.

The deterministic workloads implement the same arithmetic and masks in Zincar
and JavaScript; every timed run had to produce the exact stdout bytes below,
empty stderr and exit status 0 (and stdout's SHA-256 was checked against the
expected output digest):

| Workload | Printed output |
| --- | --- |
| empty | no output |
| hello | `hello` |
| loop-sum-100M (sum 0..99,999,999 masked to 16 bits) | `36736` |
| fib-iter-20M (iterative Fibonacci masked to 31 bits) | `325664709` |
| sieve-2M (prime count below 2,000,000) | `148933` |
| fib-rec(35) (naive recursion) | `9227465` |

Each workload was invoked as `zincar run ./<workload>.zcr` (standalone driver),
`<checkout>/bin/zincar run ./<workload>.zcr` (default installed launcher or the
forced source fallback), `node ./<workload>.js` or
`bun ./<workload>.js`. Timing scope is whole-process wall time from spawn to
exit on a monotonic clock, with stdout/stderr captured and the exit status
checked. For the default launcher, the timed path is Python startup,
native-driver manifest/source-hash validation, and `exec` of the standalone
driver, which compiles, assembles and executes the script from scratch in memory
with no compiler/assembler cache, warm worker or disk artifact. For the forced
source fallback it is Python startup, installed-JIT manifest/hash validation,
installed compiler and assembler subprocesses, then sealed-`memfd` execution of
the child. The standalone driver is static-binary startup with the embedded
standard library, forked in-process compiler and assembler, then sealed-`memfd`
execution; no Python, external toolchain or checkout is involved. Node.js and
Bun are runtime startup, script parse/compile (V8/JavaScriptCore JIT) and
execution; there is no ahead-of-time Zincar-style build step.

One discarded warm-up per workload and mode warmed the OS page cache and CPU;
then 11 measured repetitions ran interleaved with the workload and mode order
rotated each repetition. OS caches are warm, but no Zincar tool cache exists or
is reused. Values below are median (min) milliseconds:

| Workload | Launcher default dispatch | Launcher source fallback | Standalone native driver | Node.js v26.15.1 | Bun 1.5.0 |
| --- | ---: | ---: | ---: | ---: | ---: |
| empty | 112.03 (109.90) | 116.97 (113.24) | 16.52 (10.49) | 63.04 (57.06) | 7.61 (6.58) |
| hello | 143.71 (141.61) | 151.27 (145.50) | 77.07 (74.46) | 62.94 (56.41) | 7.77 (6.60) |
| loop-sum-100M | 264.73 (259.36) | 268.92 (262.93) | 197.58 (191.08) | 176.25 (168.21) | 170.29 (168.77) |
| fib-iter-20M | 173.03 (169.81) | 176.40 (172.56) | 105.73 (102.25) | 113.72 (107.87) | 35.88 (33.87) |
| sieve-2M | 167.08 (165.05) | 171.51 (168.53) | 102.45 (99.53) | 94.06 (88.94) | 28.89 (26.83) |
| fib-rec(35) | 279.92 (274.32) | 287.91 (281.43) | 216.68 (212.66) | 312.75 (308.76) | 165.41 (154.53) |

Within-mode spreads were moderate on the shared 4-vCPU container: standalone
driver min-max ranges were 10.49-20.81 ms on empty, 74.46-81.50 ms on hello and
191.08-206.54 ms on loop-sum; launcher default ranges were 109.90-115.00 ms,
141.61-172.13 ms and 259.36-271.78 ms on those cases; a few background-load
outliers appeared in the source-fallback and Node ranges (for example source
hello reached 336.55 ms and Node fib-rec reached 489.42 ms). On the empty script
the standalone driver's 16.52 ms median includes compile+assemble+exec and
avoids the Python launcher's ~100 ms fixed startup+validation overhead; Node.js
and Bun are runtime-JIT startups (63.04 ms and 7.61 ms). The launcher's default dispatch
replaces the installed-JIT path with the validated standalone binary but still
pays Python startup and manifest validation, so on short scripts its median is
only a few milliseconds below the forced source fallback; the standalone
executable itself removes that fixed Python cost. Once a script uses `std.io` or
runs compute, compile cost is amortized; on these single-host microbenchmarks
all five modes stay within a small factor (for example loop-sum 170-269 ms and
fib-rec 165-313 ms across all modes). These are whole-process numbers on one
shared 4-vCPU container, not a language ranking or CI threshold.

### Opt-in repeat-run cache on Linux x86-64

The explicit `zincar run --cache` mode was measured on the same host after one
warm-up cache miss, with 9 interleaved hit repetitions per mode. The standalone
driver used embedded standard sources; the installed launcher ran with debug
diagnostics enabled to assert each run reported `run cache hit`. Values are
median (min) milliseconds from spawn to exit:

| Workload | Standalone `zincar run --cache` hit | Installed launcher `run --cache` hit |
| --- | ---: | ---: |
| hello | 27.90 (26.72) | 131.56 (126.77) |
| loop-sum-100M | 142.83 (140.54) | 251.45 (234.87) |
| fib-rec(35) | 158.68 (154.30) | 255.52 (252.44) |

Caching removes the in-memory compile and assemble steps; the standalone driver
saves about 50-60 ms on `hello`, `loop-sum-100M` and `fib-rec(35)` compared with
its uncached medians above. The installed launcher still pays Python startup, native-manifest
validation and source/entry hash checks before exec, which is why its cache hit
remains slower than invoking the standalone driver directly. No cache directory
is read or written in the default mode.

## macOS arm64 (historical, not remeasured)

Host: macOS 27.2.1 (Darwin 27.2.0), Apple Silicon arm64, Python 3.9.6, Apple clang 21.0.0.
Reproduce with (macOS arm64 only; `tests/jit_bench.py` skips other hosts):

```sh
python3 -I -B tests/jit_bench.py
# optional: JIT_BENCH_INSTALL_REPEATS=1 JIT_BENCH_REPEATS=5
```

The script stages fresh source checkouts with no `.build`, runs the real source installer
(`python3 tools/bootstrap.py --install`), then executes never-run empty/filter scripts through the
freshly installed launcher. There is no `prepare-jit`, `--jit`, `--no-write`, or warm-cache step.
Every measured execution validates exit code, exact stdout and stderr bytes. Installation and
execution are measured separately and are never added together.

### Installation (fresh staged source checkout)

Three independent fresh installs; reported as median and range. This includes seed/anchor/compiler
toolchain, `jitc`, `jit_runner`, and manifest installation.

| Install runs | Wall time median (ms) | Wall time range (ms) | Peak RSS (MiB, single-process max) |
| ---: | ---: | ---: | ---: |
| 3 | 38286 | 31686-45990 | 51.5 |

### Execution (freshly installed launcher; empty script and small filter)

Installed single-file JIT: `<installed>/bin/zincar run ./script.zcr` from a separate working
directory. The native baseline is the same script built once with the installed `zincar build`
and then executed directly. Values are medians of 15 interleaved launches (mode and case order
alternate); the empty script has no stdout, so first-output latency is not applicable.

| Mode | Case | First output (ms) | Total (ms) | Peak RSS (MiB, single-process max) |
| --- | --- | ---: | ---: | ---: |
| installed zincar run (single-file JIT) | empty script | - | 52.39 | 18.1 |
| installed zincar run (single-file JIT) | small stdin filter (1024 B) | 50.29 | 53.99 | 18.2 |
| native baseline (built executable) | empty script | - | 2.36 | 1.5 |
| native baseline (built executable) | small stdin filter (1024 B) | 1.83 | 2.06 | 1.5 |

### RSS measurement scope

RSS is the `maximum resident set size` reported by `/usr/bin/time -l` for the wrapped command:
it is a **single-process maximum across the process tree, not the summed RSS of concurrently live
processes**. The installed JIT execution keeps the Python public launcher alive while the separate
runner and `jitc` compiler run, so its reported peak is dominated by the Python process.
Installation peak RSS is the maximum single process during the bootstrap/JIT tool build (mainly
the compiler compiling `jitc`). Native baseline execution is the direct built executable.

The measured execution path writes no toolchain cache, temporary file, or executable; the script
itself may still write user-specified files. Installation writes the paired tools and manifest
under the fresh checkout's `.build/` as part of `tools/bootstrap.py --install`.
