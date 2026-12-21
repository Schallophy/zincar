# Single-file JIT benchmarks

This page records two separate measurements. The Linux x86-64 section is the
fresh comparison of the source launcher, standalone native single-binary
driver, Node.js and Bun. The macOS arm64 section is the original installed-JIT
benchmark retained as history and was not remeasured in this refresh.

## Linux x86-64: source launcher, standalone native driver, Node.js and Bun

Host and versions: Ubuntu 26.04.1 LTS, Linux `7.0.0-48-generic` x86_64, Intel
Xeon E5-2650L v4 @ 1.70 GHz, 4 vCPUs, repository commit `25d4fdb`, Python
3.14.4, Node.js v26.15.1, Bun 1.5.0. The standalone driver was built from that
checkout with the commands in
[native distribution prerequisites](../docs/native-distribution-plan.md#build-and-use-the-native-single-binary-driver)
using `/usr/bin/clang-18` (Ubuntu clang 18.1.8), then copied to a clean bin
directory as `zincar` (`2,674,296`-byte static ELF, SHA-256
`5cfb27cc7717a64c328f5ccad477b56e9b8bb752b6c788d660e49c2905181e4b`). It was
invoked by name with `PATH` containing only that clean bin directory and `HOME`
pointing at an empty temporary directory, from a separate workload directory;
no checkout, Python, Clang or helper file was reachable on `PATH`. The Python
launcher was `<checkout>/bin/zincar run ./workload.zcr` with
`PATH=/usr/bin:/bin` (the launcher's `#!/usr/bin/env python3`) and the same
working directory. Node.js and Bun ran the mirrored `.js` files by absolute
executable path.

The deterministic workloads implement the same arithmetic and masks in Zincar
and JavaScript; every timed run had to produce the exact stdout bytes below,
empty stderr and exit status 0:

| Workload | Printed output |
| --- | --- |
| empty | no output |
| hello | `hello` |
| loop-sum-100M (sum 0..99,999,999 masked to 16 bits) | `36736` |
| fib-iter-20M (iterative Fibonacci masked to 31 bits) | `325664709` |
| sieve-2M (prime count below 2,000,000) | `148933` |
| fib-rec(35) (naive recursion) | `9227465` |

Each workload was invoked as `zincar run ./<workload>.zcr` (standalone driver),
`<checkout>/bin/zincar run ./<workload>.zcr`, `node ./<workload>.js` or
`bun ./<workload>.js`. Timing scope is whole-process wall time from spawn to
exit on a monotonic clock, with stdout/stderr captured and the exit status
checked. For both Zincar paths every timed invocation compiles, assembles and
executes the script from scratch in memory, with no compiler/assembler cache,
warm worker or disk artifact:

- Python launcher: Python startup, installed-manifest/hash validation,
  installed compiler and assembler subprocesses, then sealed-`memfd` execution
  of the child.
- Standalone native driver: static-binary startup with the embedded standard
  library, forked in-process compiler and assembler, then sealed-`memfd`
  execution; no Python, external toolchain or checkout is involved.
- Node.js / Bun: runtime startup, script parse/compile (V8/JavaScriptCore JIT)
  and execution; there is no ahead-of-time Zincar-style build step.

One discarded warm-up per workload and mode warmed the OS page cache and CPU;
then 9 measured repetitions ran interleaved with the workload and mode order
rotated each repetition. OS caches are warm, but no Zincar tool cache exists or
is reused. Values below are median (min) milliseconds:

| Workload | Python `bin/zincar run` | Standalone native driver | Node.js v26.15.1 | Bun 1.5.0 |
| --- | ---: | ---: | ---: | ---: |
| empty | 102.36 (98.69) | 8.56 (8.21) | 55.57 (49.07) | 9.63 (8.96) |
| hello | 131.30 (127.83) | 67.25 (65.22) | 57.95 (52.10) | 9.60 (9.38) |
| loop-sum-100M | 231.67 (230.22) | 170.01 (167.18) | 162.10 (153.47) | 157.27 (154.55) |
| fib-iter-20M | 156.89 (152.61) | 92.75 (91.83) | 104.39 (98.28) | 33.49 (32.38) |
| sieve-2M | 154.35 (151.53) | 90.33 (88.88) | 84.17 (76.03) | 28.04 (26.68) |
| fib-rec(35) | 257.57 (248.88) | 192.06 (187.00) | 283.14 (280.02) | 151.58 (145.47) |

Within-mode min–max spreads were small relative to the compute times: the
native driver ranged 8.21–9.15 ms on empty and 167.18–172.92 ms on loop-sum,
the Python launcher 98.69–106.47 ms and 230.22–239.19 ms on those cases, and
Node.js was the widest at 52.10–70.87 ms on hello and 153.47–181.32 ms on
loop-sum. On the empty script the standalone driver's 8.56 ms includes
compile+assemble+exec and avoids the Python launcher's ~94 ms fixed overhead
(102.36 ms), while Node.js and Bun are runtime-JIT startups (55.57 ms and
9.63 ms). Once a script uses `std.io` or runs compute, that fixed cost is
amortized; on these single-host microbenchmarks all four modes stay within a
small factor (for example loop-sum 157–232 ms and fib-rec 152–283 ms across
all four). These are whole-process numbers on one shared 4-vCPU container, not
a language ranking or CI threshold.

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
