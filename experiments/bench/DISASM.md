# bench instruction-level profile (macos-aarch64)

> Date: 2026-12-12
> Tools: `.build/bootstrap/macos-aarch64/zincar1` + `zincar-as` (three-generation sha256 `542edf7b9312806f…`)
> Inputs: `experiments/bench/*.zcr` (8 files)
> Reproduce: see §5 at the end; the tables are generated directly by `experiments/bench/disasm.py`.

This is a **static** profile: it only counts the `.s` text zincar itself emits. It answers "which instructions can register allocation
stack-slot promotion / regalloc shave off each iteration", not why wall time moves. Runtime numbers are in
`RESULTS.txt`; for the methodology see `spec/optimizer.md §3`.

---

## 0. One-line conclusion

**Every hot loop spends 30%–44% of its static instructions reading and writing `x29` stack slots** (`ldur`/`stur` plus
slot address setup), while loop-carried scalars are usually only 3–5 values. Promoting loop variables, accumulators and base
addresses from stack slots to registers is the widest-reach, simplest cut available. Address scaling, by contrast, is **all**
`mul`: across the 8 cases there are only 2 `lsl` in bits, both data shifts, not one of them used
for addressing — that is the target for planned optimization work strength reduction.

---

## 1. Methodology (with ambiguity notes)

- **Hot loop**: the loop that holds the case's inner work. The script picks it from an explicit map, not by static
  inference (static information does not know the trip count):
  `arith/bits/branch/calls → main:L1`, `list → walk:L1`, `matrix → mul:L7`,
  `strscan → scan:L1`; `fib` has no loop, so its hot region is **the entire `fib` function body** (about 48
  million calls, the body is the hot region). The map is `HOT` / `HOT_FUNC` at the top of `disasm.py`.
- **Loop body**: the natural loop (back-edge definition) — the header plus every block reachable
  from the latch backwards without crossing the header. Not the "contiguous header..latch interval"
  (exit blocks in the middle would be miscounted), and not "dominated by header + can reach latch"
  (an inner loop's exit block flows back through the outer back edge and gets over-counted; matrix's `L9` is one of those).
- **Static instructions**: each assembly instruction in the loop body counts as 1, **including** the compares/branches in
  the header, **excluding** the function prologue/epilogue (except fib, whose hot region is the whole function).
- **Categories**:
  - `stack` = `ldur`/`stur` + `sub/mov xN, x29, #` slot address setup + the
    `ldr/str [x9]` immediately after it (>256 large frames). `sub x0, x29, #` (alloca address-of) also counts.
  - `data` = `ldr/str/ldrb/strb` whose base is not `x29` (pointer dereference, struct fields).
  - `alu` = add/sub/mul/sdiv/msub/and/orr/eor/lslv/asrv/cmp/cset/cneg/csel…
  - `mov` = mov/movz/movk/movn (constant materialization; constants re-issued every iteration show up separately).
  - `branch` = b/cbnz/cbz; `call` = bl; `other` = adrp/svc/ret/stp/ldp.

---

## 2. zincar hot-loop static instruction table

| case | hot region | instr | stack | alu | mov | br | bl | data | mul | lsl | main redundancy per iteration |
|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| arith | `main:L1` (latch L2) | **34** | 13 | 11 | 7 | 3 | 0 | 0 | 1 | 0 | `s` (`-8`) loaded 3× / stored 2× per iteration; `i` loaded 3×; constants 7/3/13/4/1 re-issued every iteration; `/3` and `%13` one `sdiv` each (`%` adds another `msub`) |
| bits | `main:L1` | **32** | 14 | 8 | 5 | 3 | 2 | 0 | 0 | 1 | `x` loaded 2×, `pc` load+store, `i` loaded 2×; two `bl` per iteration (lfsr/pop16), each with its own prologue/epilogue; loop-bound constants movz/movk re-issued every iteration |
| branch | `main:L1` | **31** | 11 | 7 | 8 | 3 | 2 | 0 | 1 | 0 | the LCG's a/c/mask take 5 movs per iteration, plus 2 for the loop bound and 1 for the increment; `x/st/acc/i` all go through the stack; the real work is in `step`/`classify` (186 / 166 static instructions), not in the 31-instruction driver |
| calls | `main:L1` | **38** | 15 | 12 | 6 | 3 | 2 | 0 | 0 | 0 | `i` loaded 5× per iteration; `acc` loaded/stored 5× per iteration; `%3` and `%32` one `sdiv`+`msub` each; arguments moved around both `bl` |
| fib | whole `fib` function | **30** | 9 | 6 | 6 | 2 | 2 | 0 | 0 | 0 | each call spills `n`, the `fib(n-1)` return value and the `fib(n-2)` argument to a slot; two `bl`; `n` loaded once before each recursion |
| list | `walk:L1` (latch L5) | **50** | 19 | 11 | 7 | 5 | 0 | 8 | 0 | 0 | per node: `p` goes through the stack → `ldr val`; `out.sum/max/count` each loaded (+ stored); `p = p.next` is `ldur p; mov #8; add; ldr`, 4 instructions; `v` and the temp each spill to a slot |
| matrix | `mul:L7` (latch L8) | **39** | 15 | 13 | 6 | 3 | 0 | 2 | **5** | 0 | per element two address chains: `a[i*N+k]` and `b[k*N+j]` take two `mul` each (×256, ×8), `k` loaded 2× per iteration; `s` load/store; `#256` and `#8` re-issued every iteration; 1 `mul` is the multiply-accumulate |
| strscan | `scan:L1` (latch L17) | **113** | 36 | 29 | 22 | 19 | 0 | 7 | 0 | 0 | `buf+i` recomputed per byte (`ldur buf; ldur i; add`); one `+1` on `out.bytes` needs load/add/store with the address recomputed twice (about 12 instructions); the `||` chain turns each `==` into `cset eq` then `cmp 0; cset ne` (3 extra per item); `inword` goes through the stack |

**The highest stack shares are bits main (14/32 = 44%), list/calls/arith/matrix
(38%–39%), strscan (32%).** Nearly all of those stack operations are repeated load/store of the same loop-carried scalar,
not necessary spill.

---

## 3. Comparison with clang -O2 -fwrapv

On the clang side `.s` comes from `clang -O2 -fwrapv -std=c11 -S`, and the loop body is counted by the same methodology
(machine code spot-checked with `otool -tV`). clang inlines every small function, so the table below is not strictly
comparable on branch/calls/fib; those rows are marked.

| case | zincar hot region static | O2 hot region static | static ratio | mechanism visible in O2 |
|---|---:|---:|---:|---|
| arith | 34 | **10** | 3.4× | `s`/`i` both in registers; `/3`, `%13` become `umull`/`smulh` multiply-add; zero stack accesses |
| bits | 32 + pop16 inner 17 = 49 | 14 + pop16 inner 6 = **20** | 2.5× | `lfsr`/`pop16` inlined; `x/acc/pc/i` in registers; pop16 is still a bit-by-bit loop (**no `cnt`**) |
| branch | 31 driver (+ all branches of step 186 / classify 166) | 75 (every path inlined into one loop body) | not comparable | the state machine and the 16-way classifier inlined/merged wholesale; each iteration takes one of those paths |
| calls | 38 driver + 7 callees, 124 instructions (162 total) | **18** | not comparable | everything inlined; even/odd mutual recursion becomes `and #0x1f` + one parity loop; zero argument movement |
| fib | 30 (whole function) | 8 (loop body) + function entry/exit, about 19 for the whole function | 1.6× (whole function) / 3.8× (hot path) | one recursion turned into a loop (tail-recursion style simplification), `n`/accumulator in callee-saved registers |
| list | 50 | **3** (`ldp; add; cbnz`) + 5 in the outer loop | 6.3× (outer ratio) / 16.7× (inner) | `p` in a register, `p.next` grabs both fields at once with `ldp`; sum in a register; max/count eliminated from the repeated loop entirely (computed only on the first walk) |
| matrix | 39 / element | **9 / 2 elements = 4.5 / element** | 8.7× | both address chains become pointer induction (`ldp/ldr [x15],#16`, `ldr [x16]`, `[x16,#2048]`); zero stack accesses; k loop unrolled 2 |
| strscan | 113 (whole loop body) | **23** (whole loop body; typical letter path about 15) | 4.9× (static body) / about 5× (typical path, zincar about 75–90) | `buf`/counters/`inword` in registers; `ldrb [buf+i]` + pointer increment; the `||` chain collapses into 3 compares + conditional branches; bytes/lines/words written back once at the end |

Takeaways:

- **O2's wins are highly consistent**: loop-carried scalars into registers → zero stack accesses per element; address
  induction replacing the `i*N+k` multiply-add; small functions inlined. The first two map exactly onto register allocation + planned optimization work.
- **matrix is the worst on mul**: zincar has 5 `mul` per element (4 of them addressing), O2 has zero addressing
  `mul` per 2 elements (its 2 `madd` are multiply-accumulate, not addressing).
- **The popcount correction for bits**: `spec/optimizer.md §1.2` claims "O2 turns pop16 into a single
  `cnt`", but measured Apple clang 21 does not do that pattern match and still emits the `and/add/cmp/lsr/b.hi`
  bit-by-bit loop. bits' gap comes from inlining + registers, not `cnt`; the aliasing/escape analysis/popcount popcount
  pattern match should not be treated as bits' "main cause".
- The static ratios for branch/calls/fib are unusable: zincar's work is spread over several functions while O2 inlines
  everything and merges the branch tails. For those three cases the gap is more
  honest in wall (1.98× / 10.55× / 1.85×).

---

## 4. mul vs lsl (the whole `.s`)

| case | `mul` | `lsl`/`lslv` | notes |
|---|---:|---:|---|
| arith | 2 | 0 | lib `zcr_argv`'s 8-byte scaling + `i*7` |
| bits | 1 | 2 | the only `mul` is in lib `zcr_argv`; both `lslv` are data shifts (`x<<1`, `x<<3`), not addressing |
| branch | 2 | 0 | lib `zcr_argv` + the LCG's `x*a` |
| calls | 4 | 0 | lib `zcr_argv` + `g2`'s ×3 + `mix4`'s ×5, ×3 |
| fib | 1 | 0 | only lib `zcr_argv`; `fib` itself has no multiplication |
| list | 3 | 0 | lib `zcr_argv` + `i*NODE`, `i*13` (building the list) |
| matrix | **15** | 0 | lib `zcr_argv` + `fill` 4 + `mul` k loop 5 (4 are `*256`/`*8` addressing) + `checksum` 3 (including `i*8`) |
| strscan | 4 | 0 | lib `zcr_argv` + `fill`'s `i*37` + `main`'s `words*3`, `lines*7` |

**Not one `lsl` is used for address scaling.** Every `a[i]` is `mov #8; mul`, every
`a[i*N]` is `mul #256; add i; mul #8`. planned optimization work's "power-of-two multiply becomes a shift / induction
variable recurrence" has direct, countable payoff here, especially in matrix.

---

## 5. Top targets for register allocation (stack slot promotion / regalloc)

Ranking basis: stack share × executions per iteration × current gap to O0/O2. All three fit the
register allocation acceptance shape in `spec/optimizer.md §3` (list/strscan median ≥15–20%).

### ① `list.walk` (50 instructions → estimated 32–35)

- **Current state**: 19/50 are stack operations, 8 are data accesses. Per node only `p`, `v` and `sum/max/count`
  are live; `p = p.next` additionally goes through `ldur p; mov #8; add; ldr`.
- **register allocation mechanism**: promote `p`, `v`, the `out` pointer and the temps to callee-saved
  (`x19`–`x28`), spilling at call/label boundaries. `out.sum/max/count` are memory fields, so per
  `spec/optimizer.md §5.4` they still load/store every iteration conservatively (left to the aliasing/escape analysis/popcount escape/alias
  work), but the other 15–17 stack instructions can go.
- **Expected**: about −30% static; wall pushed down 15%+ from 1.52×O0 / 6.89×O2.
  O2's 3 inner instructions are the ceiling (alias information is needed to move max/count out of the repeated loop).

### ② `strscan.scan` (113 instructions → estimated 78–85, then planned optimization work on top gets to ~50)

- **Current state**: 36/113 stack (32%), plus 22 `mov` and a lot of repeated address construction: `buf+i`
  recomputed per byte, each `out.bytes/lines/words` field address recomputed twice per byte.
- **register allocation mechanism**: promote `i`, `buf`, `n`, `out` and `inword` to registers; the `out` base needed for
  struct field addresses is loaded once. About 30 of the 36 stack instructions can go.
- **Expected**: −25%–30% static; what disappears is exactly what RESULTS calls out, "the loop variable/buffer pointer
  reloaded for every IR instruction". Wall target ≥15% (currently 1.54×O0 / 3.73×O2). After that,
  planned optimization work's `buf+i` induction + `||` chain simplification can cut another 25–30.

### ③ the innermost k loop of `matrix.mul` (39 instructions → estimated 24–26, ~12 after planned optimization work)

- **Current state**: 15/39 stack, 5 `mul` (4 addressing), 2 data; executed once per element,
  16.7M iterations, the largest absolute static instruction count.
- **register allocation mechanism**: `i/j/k/s/a/b/c` are all loop-carried scalars; promotion removes 13–15
  stack instructions; `k` (loaded 2× per iteration), `i` and `j` are loaded once.
- **Expected**: 39 → ~25 per element; planned optimization work turns `i*256` and `k*256` into recurrences and `*8` into
  `lsl #3`, reaching ~12–15. Today zincar is only 14% slower than O0 but 1.9× slower than O2, and
  its instructions per element are 8.7× O2's — this is the loop with the largest combined payoff from
  "stack promotion + strength reduction" across both phases.

### Secondary (not the first register allocation cut, but the same batch)

- **arith main**: 13 of the 34 are stack, 7 are constant movs. It is the case with the largest wall
  (182 ms). regalloc can cut about 10 for `s`/`i`; but the `sdiv/msub` for `/3` and `%13` has to wait for planned optimization work,
  so stack promotion alone only gets ~10–15%.
- **bits main / branch main**: stack share is not low (44% / 35%), but each iteration still makes 2 calls;
  the payoff waits for inlining inlining, otherwise only the load/store in the driver goes away.
- **calls**: 15 of the 38 driver instructions are stack, but the 10.6×O2 is mainly inlining (inlining),
  so register allocation's argument-movement payoff is limited. **Do not put calls in the first register allocation batch**.

---

## 6. Reproduce

```sh
PY=python3.12 ./tools/bootstrap.py
python3.12 experiments/bench/disasm.py            # main table
python3.12 experiments/bench/disasm.py --all      # plus every loop of every non-lib function
python3.12 experiments/bench/disasm.py --keep /tmp/zincar-disasm
# clang comparison (compiles .c only):
clang -O2 -fwrapv -std=c11 -S -o /tmp/X.O2.s experiments/bench/X.c
otool -tV /tmp/zincar-disasm/compiler/X.zincar | less
```

The script only takes `zincar1`/`zincar-as` from `.build/bootstrap/<target>/`; nothing on the `.zcr` side calls
clang, which is used only for the `.c` comparison. The temp directory is deleted automatically; `--keep` keeps the `.s`.
