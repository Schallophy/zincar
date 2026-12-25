# Pure-compute CLBG ports in Zincar

This directory contains single-threaded Zincar ports of all ten tasks on the
current [The Computer Language Benchmarks Game](https://benchmarksgame-team.pages.debian.net/benchmarksgame/)
task list, matching C references, a small correctness/timing driver, and the
local results from running them here. (`chameneos-redux` is no longer listed on
the current site, and Zincar has no threads.)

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
| `fasta.zcr` | [fasta](https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/fasta.html) | `25000000` | FASTA text, 60 columns per line |
| `binarytrees.zcr` | [binary-trees](https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/binarytrees.html) | `21` | tree depth/check lines |
| `pidigits.zcr` | [pidigits](https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/pidigits.html) | `10000` | `3141592653\t:10` ... |
| `reversecomplement.zcr` | [reverse-complement](https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/revcomp.html) | stdin FASTA | reverse-complemented FASTA, same headers/line breaks |
| `knucleotide.zcr` | [k-nucleotide](https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/knucleotide.html) | stdin FASTA | 1/2-mer frequencies + five longer k-mer counts |
| `regexredux.zcr` | [regex-redux](https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/regexredux.html) | stdin FASTA | nine pattern counts + `10245`, `10000`, `5262` |

`CLBG_N` is an optional decimal override read through
[`lib/env.zcr`](../../lib/env.zcr). With no variable set, each program uses its
official default. A malformed, zero, or out-of-range value prints a short
message on stderr and exits nonzero:

```sh
$ CLBG_N=0 ./nbody
nbody: invalid CLBG_N (expected a decimal integer in 1..1000000000)
```

The last three tasks ignore `CLBG_N` and read FASTA from stdin. The published
outputs for them correspond to the FASTA benchmark's `N=1000` fixture: 10,245
input bytes and 10,000 sequence bases. `run.sh` generates that fixture with
`c/fasta.c 1000`, and also tests larger generated fixtures against C.

The supported maxima are deliberately the official sizes for the fixed-buffer
programs: spectral-norm `5500`, fannkuch-redux `12` (12! already takes minutes),
mandelbrot `16000` (the fixed row buffer is 2000 bytes), fasta `25000000`,
binarytrees `21`, and pidigits `10000`. n-body accepts any positive size up to
1,000,000,000.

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

- `nbody.zcr`, `spectralnorm.zcr`, `fannkuchredux.zcr`, `mandelbrot.zcr`,
  `fasta.zcr`, `binarytrees.zcr`, `pidigits.zcr` — the parameterized ports.
  Each is `main(hp, sp) i64` and reads `CLBG_N` from `sp`.
- `reversecomplement.zcr`, `knucleotide.zcr`, `regexredux.zcr` — the
  stdin-driven FASTA ports.
- `clbg_util.zcr` — named local module (`module clbg_util;`) with the shared
  `CLBG_N` parser and fixed-nine-decimal formatter. Builds register it with
  `--module-source experiments/clbg/clbg_util.zcr`; the CLBG Zincar sources use
  modules and contain no textual `include` directives.
- `c/nbody.c`, `c/spectralnorm.c`, `c/fannkuchredux.c`, `c/mandelbrot.c`,
  `c/fasta.c`, `c/binarytrees.c`, `c/pidigits.c` — C oracles/baselines
  mirroring the official algorithms.
- `c/reversecomplement.c`, `c/knucleotide.c`, `c/regexredux.c` — C
  oracles/baselines for the input-driven tasks.
- `run.sh` — builds, verifies and times everything using only POSIX shell.

## Build and run

From the repository root:

```sh
clbg_util=experiments/clbg/clbg_util.zcr

./bin/zincar build --opt experiments/clbg/nbody.zcr --module-source "$clbg_util" -o /tmp/nbody
CLBG_N=1000 /tmp/nbody            # published correctness output
/tmp/nbody                        # official timed size (slow)

./bin/zincar build --opt experiments/clbg/spectralnorm.zcr --module-source "$clbg_util" -o /tmp/spectralnorm
/tmp/spectralnorm                 # 1.274224153

./bin/zincar build --opt experiments/clbg/fannkuchredux.zcr --module-source "$clbg_util" -o /tmp/fannkuch
/tmp/fannkuch                     # both official lines

./bin/zincar build --opt experiments/clbg/mandelbrot.zcr --module-source "$clbg_util" -o /tmp/mandelbrot
CLBG_N=200 /tmp/mandelbrot > /tmp/mandelbrot.pbm

./bin/zincar build --opt experiments/clbg/fasta.zcr --module-source "$clbg_util" -o /tmp/fasta
CLBG_N=1000 /tmp/fasta

./bin/zincar build --opt experiments/clbg/binarytrees.zcr --module-source "$clbg_util" -o /tmp/binarytrees
CLBG_N=10 /tmp/binarytrees

./bin/zincar build --opt experiments/clbg/pidigits.zcr --module-source "$clbg_util" -o /tmp/pidigits
CLBG_N=100 /tmp/pidigits

CLBG_N=1000 /tmp/fasta > /tmp/input.fa

./bin/zincar build --opt experiments/clbg/reversecomplement.zcr --module-source "$clbg_util" -o /tmp/revcomp
/tmp/revcomp < /tmp/input.fa > /tmp/revcomp.fa

./bin/zincar build --opt experiments/clbg/knucleotide.zcr --module-source "$clbg_util" -o /tmp/knucleotide
/tmp/knucleotide < /tmp/input.fa

./bin/zincar build --opt experiments/clbg/regexredux.zcr --module-source "$clbg_util" -o /tmp/regexredux
/tmp/regexredux < /tmp/input.fa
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

- `CLBG_OFFICIAL=1` also runs n-body at N=50,000,000, mandelbrot at N=16,000,
  fasta at N=25,000,000, and binarytrees at N=21 once, comparing each against
  C (fasta by streaming sha256). The stdin-driven tasks always use the
  official FASTA N=1000 correctness fixture.
- `CLBG_RAW=1` also builds n-body with `--raw` and verifies the same N=1000
  output.
- `CC=clang` selects the C compiler.
- `CLBG_NBODY_N`, `CLBG_SPECTRAL_N`, `CLBG_FANNKUCH_N`,
  `CLBG_MANDELBROT_N`, `CLBG_FASTA_N`, `CLBG_BINARYTREES_N`,
  `CLBG_PIDIGITS_N` override the elapsed-time table sizes. `CLBG_INPUT_N`
  selects the generated FASTA size used for the three input-driven timing rows
  (default `500000`).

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
- fasta: N=1, 59, 60, 61, 1000 and 100000 are byte-identical to C (line-wrap
  boundaries included). With `CLBG_OFFICIAL=1`, N=25000000 is compared by
  streaming sha256.
- binarytrees: N=1, 4 and 10 are byte-identical to C. With `CLBG_OFFICIAL=1`,
  N=21 is also compared to C.
- pidigits: official N=10000 and N=1, 10, 11, 100 match C exactly.
- reverse-complement: the published FASTA N=1000 output is checked by sha256
  (`549dcdcc7df2685145e6cbdfd682469bd9c12ff1beec93c270f8ba447acd4855`)
  and matches C; N=1, 59, 60, 61 and 100000 also match C (covering buffer
  growth and line-wrap boundaries).
- k-nucleotide: the published FASTA N=1000 output matches byte for byte and C;
  N=100000 also matches C.
- regex-redux: the published FASTA N=1000 output matches byte for byte and C;
  N=100000 also matches C.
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
nbody             2000000      0.270      0.270       1828       1900     1.00
spectralnorm         1000      0.070      0.070       2304       2472     1.00
fannkuchredux          10      0.220      0.250       1828       1900     0.88
mandelbrot           2000      0.330      0.460       1828       1900     0.72
fasta              500000      0.110      0.100       1828       1772     1.10
binarytrees            15      0.130      0.320       2048       5996     0.41
pidigits             5000      0.070      0.060       1828       2028     1.17
reversecomp        500000      0.010      0.010       4104       4076     1.00
knucleotide        500000      0.050      0.050       1828       1900     1.00
regexredux         500000      0.520      0.490      19968      16876     1.06
```

The input-driven rows use a FASTA file generated by `c/fasta.c` at
`CLBG_INPUT_N=500000` (about 4.9 MiB), fed to both programs through stdin. These
runs are close to the 0.01 s `/usr/bin/time` step: fasta and pidigits vary
between 1.00 and 1.17 across repeated runs, and reversecomplement is about
1.5-2x slower than C on a 20 MiB single run (around 0.09 s vs 0.06 s including
syscalls), even though both round to 0.01 s here. The extra reverse-complement
cost is the growable raw buffer and its header scan versus libc `memchr`/stdio;
k-nucleotide is at parity after switching its nucleotide decode to a fixed
lookup table, and regex-redux is within about 10% of its specialized C
baseline.

These are checked Zincar `--opt` builds against GCC `-O2` C. The original four
scaled-size ratios match or beat the local C reference: redundant bounds checks
disappear from hot range loops, literal and power-of-two-masked indices over
fixed arrays are proved in range, f64 scalar results use xmm homes, and
`cvtsi2sd` zeroes its destination to avoid a false loop-carried dependency. On
this machine plain `cc -O3` only improves fannkuchredux (0.25 -> 0.22); the
other three C rows are unchanged, so those rows also cover `-O3` parity. The
fasta uses a Barrett reduction for the LCG modulo instead of an integer
division, and pidigits uses active-limb add/subtract plus single-quotient
division/remainder updates, bringing both to parity within the 0.01 s timer
step. binarytrees pushes and pops every deleted node through an explicit free
list in one allocated pool, which still avoids libc malloc/free overhead while
exercising the same per-node build/delete structure as C.

RSS is measured with the child replacing the measuring shell (`sh -c 'exec …'`).
Wrapping the program in `env` measures the wrapper instead, which reports a few
hundred KiB and hides the real footprint; do not use that form. The n-body row
uses the `sqrt` builtin, unrolled fixed-size pair updates, and direct
xmm-register f64 operations; it was 18.15× before the sqrt instruction landed,
12.18× before the xmm path, and 3.56× before the scheduler, xmm-f64 and
bounds-proof work.

The elapsed run used smaller sizes than the official timed sizes so five
interleaved runs stayed practical; the ratios are for orientation, not a claim
about the official sizes. Official-size single runs were:

| task | N | Zincar output / result | C agreement |
| --- | --- | --- | --- |
| nbody | 50,000,000 | `-0.169075164`, `-0.169059907` | byte-identical |
| spectralnorm | 5,500 | `1.274224153` | byte-identical |
| fannkuchredux | 12 | `3968050`, `Pfannkuchen(12) = 65` | byte-identical |
| mandelbrot | 16,000 | PBM below | byte-identical |
| fasta | 25,000,000 | FASTA text hash | byte-identical |
| binarytrees | 21 | stretch/tree/long-lived checks | byte-identical |
| pidigits | 10,000 | 10-digit lines with counts | byte-identical |
| reverse-complement | 1,000 FASTA | published reverse-complement text | byte-identical (`549dcd...`) |
| k-nucleotide | 1,000 FASTA | published 1/2-mer and k-mer counts | byte-identical |
| regex-redux | 1,000 FASTA | 9 counts + `10245`, `10000`, `5262` | byte-identical |

Official-size checks can be repeated with `CLBG_OFFICIAL=1` (plus pidigits
N=10000 and the three FASTA N=1000 fixtures on every default run).

The official mandelbrot run is 32,000,015 bytes:

```
sha256  609262469ee6a0262ccd03932e557f745c9e7b997ad17835a02a0232a64807be
```

The C reference took about 30 CPU s for the same image. Official fasta
N=25,000,000 matched C with streaming hash
`3fcf4f78104c8a65ef210fe1d469f4e473456c791225f2f1f9114f4986aa09fa`.

## Implementation notes and caveats

- **Checked mode by default.** The `--opt` build is the ordinary checked mode.
  Bounds checks, ownership and slice provenance stay on. Explicit raw boundaries
  are limited to reading the borrowed environment string in
  `clbg_util.zcr::clbg_n`, the binarytrees node-pool loads/stores, the
  regexredux input/sequence/work buffers, and reversecomplement's growable
  record buffer with raw buffered read/write; all arithmetic, tree recursion,
  k-nucleotide streaming, and lookup logic stays in ordinary Zincar. Deleted
  binarytrees nodes are returned one at a time to an explicit free list and
  reused by later trees.
- **Input-driven task limits.** reversecomplement starts at a 16 KiB record
  buffer, doubles as buffered reads arrive, and caps a record at 256 MiB.
  regex-redux caps total input at 64 MiB and work buffers at 128 MiB (enough
  for the 1.5x worst-case expansion of the `<2>` replacement); k-nucleotide
  streams in a 16 KiB buffer with no input cap.
- **reverse-complement.** The C and Zincar references preserve header bytes
  and newline positions while complementing the IUPAC table (both cases map to
  the uppercase complement) and report the published FASTA N=1000 output hash.
  Zincar scans chunks a 64-bit word at a time for `>`, copies with 8-byte
  chunks while growing, swaps in place using a saved non-newline sentinel, and
  writes the record with `sys_write`. The official C gcc #6 entry can use
  OpenMP tasks; this directory stays single-threaded like the other ports.
- **k-nucleotide algorithm caveat.** Both the C baseline and Zincar port use
  fixed 4/16-element counters for 1/2-mers and one rolling 36-bit key to count
  the five requested longer k-mers in a single pass. The official task
  description asks for a library hash table and warns that custom hash tables
  are not accepted for official submission; this is a specialized local port,
  not a claim of hash-table equivalence. Its timing should not be compared
  directly to khash/CK_HT entries.
- **regex-redux algorithm caveat.** No PCRE2 development files are installed
  here, so `c/regexredux.c` and `regexredux.zcr` implement the benchmark's nine
  fixed 8-mer patterns and five magic replacement patterns with explicit
  matchers instead of a general regex engine. The nine count patterns are
  exactly the exact 8-mers `agggtaaa`/`tttaccct` plus the eight one-position
  variants, so Zincar counts all nine in one 2-bit rolling pass while keeping
  independent non-overlap positions; replacements run as five sequential
  passes. Output matches the published file and C on the N=1000 fixture and
  N=100000, but timing measures specialized matching and is not a PCRE2
  comparison.
- **Ordinary f64 arrays and views.** The working arrays are fixed `[N]f64`
  arrays and the kernels take ordinary `readonly f64[]` / `f64[]` slices, so
  elements load as f64 directly. n-body keeps its fixed 5-body pairs unrolled
  in `main`; spectral-norm caches only the first 272 rows of A (about 2.1 MiB)
  in a fixed array for N <= 1024 and evaluates the remaining rows on the fly.
  Cached rows use four-row dot/update blocks and uncached rows preserve the
  reference formula and per-output summation order; larger N uses the
  bounded-memory slice kernels. fannkuch-redux uses 256-element fixed arrays
  and `& 255` masks, which the compiler proves safe in checked mode. Mandelbrot
  packs eight pixels per byte and skips only points conservatively inside the
  main cardioid or period-2 bulb (the epsilon keeps boundary pixels on the
  exact iteration path).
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
- **n-body official-size run.** The official N=50,000,000 single run is
  validated once rather than repeated five times; the timing table uses
  N=2,000,000. Earlier revisions took 24.31 CPU seconds with the `sqrt` builtin,
  ~86 s with the builtin alone and ~122 s with the old Newton iteration; the
  current fixed-pair unrolling and xmm path are much closer to C.
- **fannkuch-redux time.** N=12 is 479,001,600 permutations; the timing table
  uses N=10, and the official N=12 output is still verified once. The hot flip
  swaps are unrolled and the common level-1 counter step is separated from the
  general carry loop.
- **mandelbrot output size.** At N=16,000 the PBM is 15 header bytes plus
  32,000,000 pixel bytes. Rows are packed in one caller-owned 2000-byte buffer
  and written with one `io::write_all` per row, not one write per byte or pixel.
- **fasta / pidigits.** fasta uses a 64 KiB output buffer, the reference LCG
  and cumulative probability tables, and an exact Barrett reduction for the
  modulo; pidigits evaluates Machin's formula in fixed-point base 1e9 limbs
  with guarded digits, active-limb accumulation, and one division per
  quotient/remainder update, so the C and Zincar references agree without GMP.
- **No GC, explicit buffers.** The ports use fixed caller-owned stack arrays,
  explicit output buffers, and raw growable pools only where input size is
  unbounded (binarytrees nodes, reversecomplement records, regex-redux work
  buffers). k-nucleotide never buffers the sequence. No runtime garbage
  collector.
- **C references are for comparison.** They are compiled `-O2` without
  `-march=native` or special flags, and are not optimized to win a race.
- **Local reproduction only.** The machine is shared and the medians are from
  five runs; treat the ratios as an indication of checked-Zincar performance on
  this workload, not as an official Benchmarks Game measurement.
