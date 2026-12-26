# experiments/bench — zincar runtime corpus

`bench/run.zcr` only looks at three synthetic loops (compiling large files, ten million additions, an interpreter);
it answers "has the compiler itself regressed", but cannot answer "is the generated code expensive on realistic shapes".
Here we keep a fixed set of programs that can be compared byte-for-byte, putting zincar's runtime and
clang -O0 / -O2 on the same ruler.

## Corpus

Each case is one `X.zcr` plus an identically behaving `X.c`. `run.zcr` compiles
the fixed case list; add a case to its `cases_text()` and provide the matching `*.c`.

| case | shape | main stress |
|---|---|---|
| `arith` | straight-line arithmetic (30 million rounds) | `+ - * / %`, XOR, arithmetic right shift, wraparound |
| `fib` | recursion (`fib(36)`) | shortest path for call/return/branch, about 48 million calls |
| `calls` | call-heavy | small function chains, four-argument calls, even/odd mutual recursion |
| `branch` | branch-heavy | 8-state state machine + 16-way if/else classifier, LCG input |
| `strscan` | byte scanning | wc shape: a 64 KiB buffer, counting lines/words/bytes, scanned 256 times |
| `list` | pointer/data structure | build a 200,000-node linked list in main's arena, traversed 120 times |
| `matrix` | nested loops | 256×256 i64 matrix multiply + checksum (triple loop) |
| `bits` | bit operations | 31-bit LFSR + 16-bit popcount, 4 million rounds |

`arith` and `fib` are the full versions of the `bench/loop.zcr` / `examples/fib.zcr` shapes;
the "mem shapes" (`put8/get8`, `put64/get64`, pointer arithmetic) are covered together by `strscan`, `list` and
`matrix`.

Sizes are deliberately kept down: every program takes < 1 s on a normal machine (wall can reach
a few hundred milliseconds when the machine is loaded), so the whole 15-round suite also finishes in two or three minutes.

## How to run

```sh
sh tools/bootstrap.sh          # only needed once; output is in .build/bootstrap/macos-aarch64/
bin/zincar run experiments/bench/run.zcr --raw --         # 15 rounds by default
bin/zincar run experiments/bench/run.zcr --raw -- --rounds=15
bin/zincar run experiments/bench/run.zcr --raw -- --rounds=15 --with-no-regalloc  # two extra columns for attribution
```

What `run.zcr` does:

1. Compile each `.zcr` with `.build/bootstrap/<target>/zincar1` + `zincar-as`, producing the default path
   and `--opt` (intra-block constant propagation/DCE constant propagation + leaf-function register allocation arm64 leaf-function regalloc); it also compiles an
   `--opt --no-regalloc` build for behavior comparison (the zincar side only uses zincar's own tools; clang takes
   part in none of the `.zcr` steps);
2. Compile each `.c` with `clang -O0/-O1/-O2 -fwrapv -std=c11`;
3. **Verify that every product's stdout bytes and exit codes match exactly**, exiting nonzero when they differ;
4. Warm up once, then interleave N rounds in rotation order and take the median. The default timing is
   `zincar / zincar-opt / clang-O0 / clang-O2`; `--with-no-regalloc` adds `zincar-opt-norg` to the same
   round, separating the intra-block constant propagation/DCE and leaf-function register allocation contributions in one run.

The ms in the tables is the child process's **user+sys CPU time**, not wall. The reason is in
`RESULTS.txt`: the machine running the tests often has other builds, and wall counts in the
time that gets descheduled; CPU time cannot fully cancel frequency changes either, but the ratios are
far more stable. Process startup (dyld + loading) is about 1.9 ms and is included in every number, so part
of the `compiler/O2` for the small programs is a common base.

## Results

The historical measurement snapshots linked below were recorded with the
earlier standalone harness and are retained as historical data; the native
`run.zcr` runner above reproduces the current comparison.

The default-path snapshot is in [`RESULTS.txt`](RESULTS.txt) (with host/clang, the full table, and analysis).
In one line:

- `arith`, `bits`, `branch`, `fib`, `matrix` are already on the same level as clang -O0
  (0.83–1.12×O0); `arith`/`bits` are even a bit faster than -O0.
- Worse than -O0 are `strscan` (about 1.5–1.6×), `list` (about 1.3–1.6×), `calls` (about 1.2×):
  the loop variables/counters/struct fields are re-read from the stack and re-written to the stack on every IR.
- Farthest from O2 are `calls` (about 10–12×, inlining + mutual-recursion simplification), `list` (about 7×,
  register promotion), `strscan` (about 3.7–4.5×, register allocation + strength reduction).

The `--opt` comparison is in [`RESULTS-opt-2026-12-13.txt`](RESULTS-opt-2026-12-13.txt):
the leaf hot loops `list` / `strscan` / `matrix` are about 60% / 39% / 35% faster respectively,
mostly from leaf-function register allocation (`matrix` has another about 7% from intra-block constant propagation/DCE). In cases whose hot region is the
non-leaf `main`, `main` itself gets no registers (the `bits`/`branch`/`calls` gains come from the
leaf functions they call each round); `calls` is still the biggest O2 gap (about 10.6×, waiting on inlining inlining).

## Adding a case

Follow the conventions of the existing files:

- `.zcr`: the smallest shape the current language can write; `include "../../lib/io.zcr"`;
- `.c`: depends only on stdio/stdlib/stdint, using `int64_t` and wraparound semantics under `-fwrapv`;
- The output must be short and deterministic, ideally a single line; both sides `return 0`;
- Must not depend on time, addresses, uninitialized memory, random numbers, or the filesystem;
- Keep the size under < 1 s on a normal machine.

Add the case name to `cases_text()` in `run.zcr` so it joins the table.

## Limitations

This corpus answers "the relative relations of several pure-computation/memory shapes", not "coverage of most scenarios".
There is no runtime input, no `[N]T` check, no slice/null check, no I/O, no
cold-cache streaming, no string copy/sorting/trees, and only macos-aarch64 is tested. Fixed input also
gives clang -O2 the advantage of constant propagation and inlining, so the `calls`/`arith` O2 ratios are inflated.
The most worth adding next is a "read the seed from stdin" version and a checked-index version; before that,
do not take the `compiler/O2` here as a general multiplier for real programs.
