# macOS arm64 native JIT benchmark

Host: macOS 27.2.1 (Darwin 27.2.0), Apple Silicon arm64, Python 3.9.6, Apple clang 21.0.0.
Reproduce with:

```sh
JIT_BENCH_REPEATS=15 python3 -I -B tests/jit_bench.py
# optional extra class: completely empty .build checkout (fresh staged source copy)
JIT_BENCH_COLD=1 JIT_BENCH_REPEATS=15 JIT_BENCH_COLD_REPEATS=3 python3 -I -B tests/jit_bench.py
```

The four required classes are run in interleaved rounds on the same machine and input (mode order
and case order alternate every round); every measured run validates the script exit code and exact
stdout/stderr. Values below are medians of 15 interleaved launches per cell. The empty script has no
stdout, so its first-output latency is not applicable.

- **native run (cache hit)**: `zincar run SCRIPT` with the ordinary `.build/run/*.mkexe` stamp
  already valid.
- **native run (forced rebuild)**: remove that stamp before the timed run, so `zincar run` compiles
  and assembles the script again.
- **jit run (prepared, --no-write, no script cache)**: tools were prepared by
  `zincar prepare-jit`; every run strictly writes no file and JIT-compiles the script in memory.
- **jit tool first build (JIT tool cache empty)**: remove `.build/jitc.macos-aarch64` and
  `.build/jit_runner.macos-aarch64` before the timed run, so the measured `zincar run --jit`
  includes building both JIT tools plus compiling and executing the script. The base compiler
  toolchain cache is already warm here; the optional `JIT_BENCH_COLD=1` class also empties the
  entire `.build` checkout and includes seed/anchor/toolchain build cost.

| Mode | Case | First output (ms) | Total (ms) | Peak RSS (MiB, single-process max) |
| --- | --- | ---: | ---: | ---: |
| native run (cache hit) | empty script | - | 43.34 | 1.5 |
| native run (cache hit) | small stdin filter (1024 B) | 58.11 | 58.33 | 1.5 |
| native run (forced rebuild) | empty script | - | 422.07 | 1.5 |
| native run (forced rebuild) | small stdin filter (1024 B) | 398.08 | 398.88 | 1.5 |
| jit run (prepared, --no-write, no script cache) | empty script | - | 67.32 | 15.8 |
| jit run (prepared, --no-write, no script cache) | small stdin filter (1024 B) | 45.03 | 49.45 | 15.8 |
| jit tool first build (JIT tool cache empty) | empty script | - | 1239.51 | 51.5 |
| jit tool first build (JIT tool cache empty) | small stdin filter (1024 B) | 1223.51 | 1234.38 | 51.5 |

## RSS measurement scope

RSS is the `maximum resident set size` reported by `/usr/bin/time -l` for the wrapped command:
it is a **single-process maximum across the process tree, not the summed RSS of concurrently live
processes**. (A 40 MiB child + another 40 MiB child concurrently still reports about the maximum
single-process value, not their sum.) The native cache-hit row is the final exec'd standalone image
after `bin/zincar run` replaces the Python driver; the JIT row keeps the Python public driver alive
while the separate runner and `jitc` compiler run. The JIT-row RSS is therefore dominated by the
Python CLI, while the JIT tool first-build peak is the `c1` compiler building `jitc`.

The first normal `run --jit` on an empty source checkout writes the cached JIT tools under
`.build/`; that is why tool preparation is a separate contract from zero-write script execution.
The four-class table above is not a zero-write first-start claim.

## Optional full cold checkout

With `JIT_BENCH_COLD=1`, the same script also measures a fresh staged checkout whose entire
`.build/` is empty (seed/anchor/compiler toolchain plus `jitc`/`jit_runner` plus script). One
measured launch per case: empty script total 13,118 ms; filter first output 13,181 ms / total
13,196 ms; single-process max RSS 51.4-51.5 MiB. This is a cache-building first start, not a
zero-write execution.
