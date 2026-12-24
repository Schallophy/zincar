# Pure-compute CLBG ports in Zincar

This directory contains single-threaded Zincar ports of four pure-compute
[The Computer Language Benchmarks Game](https://benchmarksgame-team.pages.debian.net/benchmarksgame/)
tasks, matching C references, a small correctness/timing driver, and the local
results from running them here.

These are local reproductions, not an official Benchmarks Game submission or
ranking. The numbers depend on the machine, compiler, current system load and
the checked-versus-raw mode.

## Tasks, defaults and expected output

| file | official task | default `CLBG_N` | expected output |
| --- | --- | --- | --- |
| `nbody.zcr` | [n-body](https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/nbody.html) | `50000000` | see the n-body note below |
| `spectralnorm.zcr` | [spectral-norm](https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/spectralnorm.html) | `5500` | `1.274224153` |
| `fannkuchredux.zcr` | [fannkuch-redux](https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/fannkuchredux.html) | `12` | `3968050`<br>`Pfannkuchen(12) = 65` |
| `mandelbrot.zcr` | [mandelbrot](https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/mandelbrot.html) | `16000` | binary PBM, `P4\n16000 16000\n` plus 32,000,000 pixel bytes |

`CLBG_N` is an optional decimal override read through
[`lib/env.zcr`](../../lib/env.zcr). With no variable set, each program uses its
official default. A malformed, zero, or out-of-range value prints a short
message on stderr and exits nonzero:

```sh
$ CLBG_N=0 ./nbody
nbody: invalid CLBG_N (expected a decimal integer in 1..1000000000)
```

The supported maxima are deliberately the official sizes for the fixed-buffer
programs: spectral-norm `5500`, fannkuch-redux `12` (12! already takes minutes)
and mandelbrot `16000` (the fixed row buffer is 2000 bytes). n-body accepts any
positive size up to 1,000,000,000.

### n-body output note

The Benchmarks Game publishes
[`nbody-output.txt`](https://benchmarksgame-team.pages.debian.net/benchmarksgame/download/nbody-output.txt)
as

```
-0.169075164
-0.169087605
```

That file is the **correctness output for N = 1000**, not the timed size. At the
official timed size N = 50,000,000 the same algorithm and the Benchmarks Game's
own
[gcc-1 reference program](https://benchmarksgame-team.pages.debian.net/benchmarksgame/program/nbody-gcc-1.html)
print

```
-0.169075164
-0.169059907
```

This port follows the official update order and reproduces both pairs: the
published pair at `CLBG_N=1000`, and the timed-size pair at the default
`CLBG_N=50000000`. The C reference in `c/nbody.c` agrees at both sizes. The task
brief quotes the N=1000 pair next to N=50,000,000; the two are different runs,
and `run.sh` checks both explicitly.

## Files

- `nbody.zcr`, `spectralnorm.zcr`, `fannkuchredux.zcr`, `mandelbrot.zcr` —
  the ports. Each is `main(hp, sp) i64` and reads `CLBG_N` from `sp`.
- `clbg_util.zcr` — shared `CLBG_N` parser and fixed-nine-decimal formatter.
- `c/nbody.c`, `c/spectralnorm.c`, `c/fannkuchredux.c`, `c/mandelbrot.c` —
  C oracles/baselines mirroring the official algorithms.
- `run.sh` — builds, verifies and times everything using only POSIX shell.

## Build and run

From the repository root:

```sh
./bin/zincar build --opt experiments/clbg/nbody.zcr -o /tmp/nbody
CLBG_N=1000 /tmp/nbody            # published correctness output
/tmp/nbody                        # official timed size (slow)

./bin/zincar build --opt experiments/clbg/spectralnorm.zcr -o /tmp/spectralnorm
/tmp/spectralnorm                 # 1.274224153

./bin/zincar build --opt experiments/clbg/fannkuchredux.zcr -o /tmp/fannkuch
/tmp/fannkuch                     # both official lines

./bin/zincar build --opt experiments/clbg/mandelbrot.zcr -o /tmp/mandelbrot
CLBG_N=200 /tmp/mandelbrot > /tmp/mandelbrot.pbm
```

The C references are oracles only:

```sh
cc -O2 -o /tmp/nbody.c experiments/clbg/c/nbody.c -lm
/tmp/nbody.c 1000
```

### One-command verification and timing

```sh
sh experiments/clbg/run.sh
```

`run.sh` uses `./bin/zincar build --opt` (checked mode), compiles the C
references with `${CC:-cc} -O2`, works in a temporary directory, and removes it
on exit. It never needs a GPU or the network. A normal run takes several minutes
because it validates fannkuch-redux at the official N=12 once.

Useful environment knobs:

- `CLBG_OFFICIAL=1` also runs n-body at N=50,000,000 and mandelbrot at
  N=16,000 once, byte-comparing both against C.
- `CLBG_RAW=1` also builds n-body with `--raw` and verifies the same N=1000
  output.
- `CC=clang` selects the C compiler.
- `CLBG_NBODY_N`, `CLBG_SPECTRAL_N`, `CLBG_FANNKUCH_N`,
  `CLBG_MANDELBROT_N` override the elapsed-time table sizes.

### What `run.sh` verifies

- n-body: `CLBG_N=1000` is byte-identical to the published two lines and to the
  C reference. With `CLBG_OFFICIAL=1`, the default N=50,000,000 output is
  byte-identical to C.
- spectral-norm: official N=5500 is byte-identical to `1.274224153` and to C.
- fannkuch-redux: official N=12 is byte-identical to both official lines and
  to C.
- mandelbrot: N=7, 200 and 1000 PBMs are byte-identical to C (this covers both
  whole-byte and padded final rows). With `CLBG_OFFICIAL=1`, N=16000 is also
  compared to C.
- malformed, zero, empty and over-maximum `CLBG_N` values exit nonzero with a
  stderr message.

## Measured results

Machine: Linux x86_64, Intel Xeon E5-2650L v4 @ 1.70 GHz, 4 visible CPUs.
Zincar programs are checked `--opt` builds. C references use `cc -O2` (Ubuntu
GCC 15.2.0). The table is the median of five interleaved runs, measured by
`/usr/bin/time -f '%U %S %M'`. `z_cpu` and `c_cpu` are median user+system CPU
seconds; RSS is median maximum resident set size in KiB.

```text
task                    N      z_cpu      c_cpu      z_rss      c_rss      ratio
-------------- ---------- ---------- ---------- ---------- ---------- ----------
nbody             2000000      3.610      0.300       7872       1900    12.03
spectralnorm         1000      1.380      0.080       7888       2500    17.25
fannkuchredux          10      1.740      0.270       7912       1900     6.44
mandelbrot           2000      2.030      0.510       7896       1900     3.98
```

The previous revision of these ports (binary64 bit patterns in `u64` arrays and
`while` loops throughout) measured on the same machine and sizes:

| task | before `z_cpu` | before ratio | after `z_cpu` | after ratio |
| --- | ---: | ---: | ---: | ---: |
| nbody | 4.900 | 18.15 | 3.610 | 12.03 |
| spectralnorm | 1.440 | 18.00 | 1.380 | 17.25 |
| fannkuchredux | 1.640 | 6.56 | 1.740 | 6.44 |
| mandelbrot | 1.910 | 3.90 | 2.030 | 3.98 |

The machine is shared: this session's C medians were 0.30 / 0.08 / 0.27 / 0.51
instead of 0.27 / 0.08 / 0.25 / 0.49, so every absolute second drifted up a
little. The ratio is the more stable comparison. A separate interleaved run
(old, new-source-with-checks, new-source-with-proof, round-robin in one loop)
attributes the changes as:

| task | native f64 + rewrite | elided bounds checks |
| --- | ---: | ---: |
| nbody | about −3% | about −29% |
| spectralnorm | about −3% | about −7% |
| fannkuchredux | no change | no change |
| mandelbrot | no change | no change |

The n-body and spectral-norm hot loops no longer load `u64` bit patterns or
check every element; the remaining ratios are still dominated by the
stack-oriented lowering and (for spectral-norm) by the per-element `f64`
division, not by bounds checks. fannkuch-redux and mandelbrot index by
data-dependent values (`temp[first_value]`, `row[byte_index]`), so their checks
stay and their times are unchanged within noise.

The elapsed run used smaller sizes than the official timed sizes so five
interleaved runs stayed practical; the ratios are for orientation, not a claim
about the official sizes. Official-size single runs were:

| task | N | Zincar output / result | C agreement |
| --- | --- | --- | --- |
| nbody | 50,000,000 | `-0.169075164`, `-0.169059907` | byte-identical (87 CPU s, 7,860 KiB RSS) |
| spectralnorm | 5,500 | `1.274224153` | byte-identical (40 CPU s) |
| fannkuchredux | 12 | `3968050`, `Pfannkuchen(12) = 65` | byte-identical (303 CPU s) |
| mandelbrot | 16,000 | PBM below | byte-identical (124 CPU s, 7,796 KiB RSS) |

The official mandelbrot run is 32,000,015 bytes:

```
sha256  609262469ee6a0262ccd03932e557f745c9e7b997ad17835a02a0232a64807be
```

The C reference took about 30 CPU s for the same image.

## Implementation notes and caveats

- **Checked mode by default.** The `--opt` build is the ordinary checked mode.
  Bounds checks, ownership and slice provenance stay on. The only raw operation
  is reading the borrowed environment string in `clbg_util.zcr::clbg_n`: v0 has
  no checked view of arbitrary environment text, so the parser reads one byte
  at a time inside a small `unsafe` block and accepts digits only.
- **Native f64 arrays and views.** n-body and spectral-norm now use ordinary
  `f64` fixed arrays and `readonly f64[]` / `f64[]` views; they no longer store
  binary64 bit patterns in `u64` arrays. `f64_from_bits` and `f64_to_bits`
  remain only for the published n-body constants.
- **Proven range loops.** A `for i in 0..len(a)` whose base is a fixed `[N]T` or
  an immutable slice binding, and a `for i in 0..N` over a `[N]T` with a
  compile-time `N`, let the compiler omit the provably redundant `i < 0` and
  `i >= len/N` checks. The index must be exactly the loop binding and the loop
  must start at literal `0`; a mutable (`var`) slice, a different base, `i+1`,
  or any other bound keeps the check. A mutable slice rebound to a shorter
  slice inside the loop therefore still traps. `tests/opt.zcr` pins both the
  elided and retained IR shapes and the runtime trap.
- **Fixed-nine formatting.** `std.io` f-strings print the shortest decimal.
  `clbg_util.zcr::clbg_fixed9` scales by exactly 1e9, rounds with `+0.5` and
  prints the integer and nine zero-padded fraction digits. n-body and
  spectral-norm text matches C's `printf("%0.9f\n", ...)` byte for byte at the
  sizes checked.
- **n-body square root.** `std.math::f64_sqrt` is a deterministic,
  correctly-rounded big-integer kernel. It is exact and backend-independent,
  but the official 50,000,000-step run performs 500,000,000 square roots; using
  it in the pair loop put the official-size run at roughly 14 minutes by
  extrapolation (1,000,000 steps took 16.7 s locally). The hot loop uses a
  four-step Newton iteration started from the standard exponent-halving bit
  estimate, while the two energy evaluations still use `std.math::f64_sqrt`. On
  this workload the fast path produced exactly the same text as the hardware/std
  square root at N=1000 and N=50,000,000 (verified against C). This is the one
  deliberate numerical shortcut; it is isolated in `nbody_fast_sqrt` and
  documented there.
- **n-body official-size time.** The official N=50,000,000 single run took about
  87 CPU seconds here (RSS about 7.7 MB), down from about 122 before the rewrite,
  so it is validated once rather than repeated five times. The timing table uses
  N=2,000,000.
- **fannkuch-redux time.** N=12 is 479,001,600 permutations and took about five
  minutes in checked Zincar here, versus about 44 seconds for the C reference.
  The timing table uses N=10; the official N=12 output is still verified once.
- **mandelbrot output size.** At N=16,000 the PBM is 15 header bytes plus
  32,000,000 pixel bytes. Rows are packed in one caller-owned 2000-byte buffer
  and written with one `io::write_all` per row, not one write per byte or pixel.
- **No GC, explicit buffers.** The ports use fixed caller-owned stack arrays and
  explicit output buffers. No heap allocation, no runtime garbage collector.
- **C references are for comparison.** They are compiled `-O2` without
  `-march=native` or special flags, and are not optimized to win a race.
- **Local reproduction only.** The machine is shared and the medians are from
  five runs; treat the ratios as an indication of checked-Zincar performance on
  this workload, not as an official Benchmarks Game measurement.
