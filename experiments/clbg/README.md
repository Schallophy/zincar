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
nbody             2000000      0.960      0.270       1892       1900     3.56
spectralnorm         1000      0.520      0.070       1828       2496     7.43
fannkuchredux          10      0.500      0.240       1828       1900     2.08
mandelbrot           2000      0.930      0.450       1828       1900     2.07
```

These are checked Zincar `--opt` builds against GCC `-O2` C. The ratios still
reflect checked-mode overhead and the native backend's register/ABI paths, but
redundant bounds checks disappear from the hot range loops and signed
divide/modulo by powers of two uses shifts. The benchmark exercises those
checked paths rather than the official multi-threaded/SIMD C entries.

RSS is measured with the child replacing the measuring shell (`sh -c 'exec …'`).
Wrapping the program in `env` measures the wrapper instead, which reports a few
hundred KiB and hides the real footprint; do not use that form. The n-body row
uses the `sqrt` builtin and direct xmm-register f64 operations; it was 18.15×
before the sqrt instruction landed, 12.18× before the xmm path, and 4.61×
before the latest bounds-proof and register-allocation work.

The elapsed run used smaller sizes than the official timed sizes so five
interleaved runs stayed practical; the ratios are for orientation, not a claim
about the official sizes. Official-size single runs were:

| task | N | Zincar output / result | C agreement |
| --- | --- | --- | --- |
| nbody | 50,000,000 | `-0.169075164`, `-0.169059907` | byte-identical (24.31 CPU s, 1,892 KiB RSS) |
| spectralnorm | 5,500 | `1.274224153` | byte-identical (16.43 CPU s, 1,892 KiB RSS) |
| fannkuchredux | 12 | `3968050`, `Pfannkuchen(12) = 65` | byte-identical (93.04 CPU s, 1,828 KiB RSS) |
| mandelbrot | 16,000 | PBM below | byte-identical (61.11 CPU s, 1,828 KiB RSS) |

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
- **Ordinary f64 arrays and views.** The working arrays are fixed `[N]f64`
  arrays and the kernels take ordinary `readonly f64[]` / `f64[]` slices, so
  elements load as f64 directly. n-body keeps its pair loop in `main` over
  compile-time `[5]f64` bases; spectral-norm narrows its runtime slices with
  `u[0..n]` and loops over `len(...)`. Those shapes let the compiler prove and
  elide the redundant bounds checks. fannkuch-redux indexes by data-dependent
  values and mandelbrot stores through a computed byte index, so their bounds
  checks stay in checked mode.
- **Fixed-nine formatting.** `std.io` f-strings print the shortest decimal.
  `clbg_util.zcr::clbg_fixed9` scales by exactly 1e9, rounds with `+0.5` and
  prints the integer and nine zero-padded fraction digits. n-body and
  spectral-norm text matches C's `printf("%0.9f\n", ...)` byte for byte at the
  sizes checked.
- **n-body square root.** The hot pair loop now calls the `sqrt(f64) f64`
  builtin, which lowers to one correctly rounded hardware instruction (`sqrtsd`
  on x86-64, `fsqrt` on arm64, `llvm.sqrt.f64` on LLVM). This is the same
  operation as the C reference's `sqrt`, so the output matches byte for byte by
  construction, not by a numerical shortcut. Before the builtin existed the loop
  used a hand-written four-step Newton iteration to avoid the exact
  `std.math::f64_sqrt` big-integer kernel, which was far too slow for
  500,000,000 calls. The two energy evaluations still use `std.math::f64_sqrt`
  and are outside the timed loop.
- **n-body official-size time.** The official N=50,000,000 single run took 24.31
  CPU seconds here with the `sqrt` builtin, direct xmm f64 operations and
  proven range loops (1,892 KiB RSS), down from ~86 s with the sqrt builtin
  alone and ~122 s with the old Newton iteration. It is validated once rather
  than repeated five times. The timing table uses N=2,000,000.
- **fannkuch-redux time.** N=12 is 479,001,600 permutations and took 93.04 CPU
  seconds in checked Zincar here. The timing table uses N=10; the official N=12
  output is still verified once.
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
