# Register allocation (feasibility decision)

> Status: **whole-function register allocation is implemented**: leaf-function allocation covers leaf functions (8 caller-saved registers),
> and non-leaf allocation covers non-leaf functions (9 callee-saved registers `x19..x27` + 8 caller-saved registers;
> only values whose range crosses a `Call`/`Syscall` are forced into callee-saved). Enabled by default
> with the optimizer; `--no-opt` disables optimization and `--no-regalloc` disables allocation only. Inlining, LICM and address induction are implemented; see
> [`optimizer.md`](optimizer.md).
> Date: 2026-12-12 (leaf-function and non-leaf allocation landed on 2026-12-13)
> Upstream: the register-allocation stage of `spec/optimizer.md` §3 (backend stack-slot promotion, arm64 first).
> Prototype: `experiments/regalloc_proto/` (Python, reads `.ir` only, not on the product path).
> Evidence: the `--emit=ir` output of the 8 benches plus the compiler itself (`compiler/main.zcr`),
> its IR: 568 functions and 9030 values in total.
>
> **Current default (2026-12-25):** optimization (including register allocation) is
> enabled by default; `--no-opt` selects the unoptimized emitter and `--opt` remains
> accepted. Historical references below to "the default path without `--opt`" describe
> the original rollout and are superseded by this default-on baseline.

## x86-64 SysV native backend

Optimized Linux and Intel macOS native code can also use register homes. The
shared planner receives a target-specific pool: rbx and r12–r15 are
callee-saved; r10 and r11 are caller-saved; leaf functions can additionally
use rdi, rsi, r8 and r9. rax, rcx and rdx remain emitter scratch. A value
live across a call gets a callee-saved home or its existing stack slot.

The stack emitter remains the fallback for unoptimized code, `--no-regalloc`,
Windows, C ABI, the stack guard (which reserves r15 and r11), and functions
with unsupported syscalls or operations. Functions with more than six incoming
arguments are covered: the prologue still lands the stack-passed arguments in
their slots, and the allocator homes them like any other parameter. A function
whose only syscalls are the `write`/`exit` trap pair is also covered; the trap
is emitted with its arguments loaded from homes.

Binary64 `+`/`-`/`*`/`/`, comparisons and `sqrt` are emitted directly in xmm
registers (`e_rg_xld`/`e_rg_xst`), reading an operand from its home or stack
slot and writing the result back, with xmm0/xmm1 as scratch. f32 and the
`f64.i64` / `f64.to_i64.in_range` conversions stay on the GPR path, and no
float value itself gets an xmm home: this removes the GPR round-trip per
operation without adding a new register class.
Calls from allocated functions to a callee with stack arguments still follow
SysV stack layout. This changes neither IR nor default compilation.

---

## 0. Conclusion

**The minimal form of the recommended option (a): use "name (`tN`/`pN`)" as the allocation unit, compute
liveness over the CFG, then run linear scanning. No renaming, no SSA, no phi insertion, no reach-def analysis.**

Not being SSA is not the real blocker for register allocation. The reason is that this backend already uses **name-granularity
storage**: `collect_slots` + `kadd` give every `(tag, num)` exactly **one** stack slot
(`compiler/backend.zcr:127`), so every definition of the same `tN` writes the same slot and every use reads
the same slot. Register allocation can reuse this model directly: replace "one name, one slot" with
"one name, one home (register or slot)". The only thing the allocator has to decide is **which names
can share a register** -- this is a liveness question, not a question of which definition
this use reads.

**The first increment** (smaller than full whole-function allocation, and it does not touch the ABI or the assembler):

> Only allocate for **leaf functions** (no `Call`/`Syscall` in the body), using the 8
> caller-saved registers `x8, x10..x16`; `x9` stays as scratch for address and slot access.
> All spills still go through the existing stack slots. Enabled by `--opt`, with an added `--no-regalloc` debug switch.
> **No changes** to the prologue/epilogue, the ABI, the assembler, or IR.

Static effect of the prototype on the three target hot loops (real `.s` baseline → estimate):

| case | hot region | current instructions | current `ldur/stur` | estimated instructions | estimated stack accesses |
|---|---|---:|---:|---:|---:|
| list | `walk:L1` | 50 | 19 | **21** | **0** |
| strscan | `scan:L1` | 113 | 36 | **69** | **0** |
| matrix | `mul:L7` | 39 | 15 | **25** | **1** |

Estimate for whole-function allocation (all functions) on the 8 cases: with 8 registers every function
has 0–1 spills (only `mul` of the three target functions has 1); with 10 callee-saved registers the count is 0.
Stack accesses in the hot loop drop to 0–1.

### 0.1 Measured results after landing (leaf-function allocation, 2026-12-13)

Implementation: `compiler/regalloc.zcr` (CFG + liveness + linear scanning) and
`am_inst_rg` in `compiler/backend_arm64.zcr`. The whole chain is enabled under `--opt`,
and `--no-regalloc` disables allocation only, keeping the intra-block constant propagation and dead-code elimination pass.

| Item | Result |
|---|---|
| Stack accesses in the hot loop (DISASM counts) | list `19→0`, strscan `36→0`, matrix `15→2` |
| Whole-program wall (against the default baseline) | list **+59%**, strscan **+38%**, matrix **+28%** |
| Default path (without `--opt`) | IR / assembly / three-generation hash byte-identical |
| `--opt --no-regalloc` | byte-identical to the `--opt` assembly before the new emitter was wired in |
| Default arm64 three-generation hash (current) | `670eb727910c29ca26d1b8e0ac77d950cc39e5e3c820031afc67f39a0d827a1a` |
| `--opt` self-host hash (at leaf-function allocation) | `50e631a9072be1a3c24d80245c753a1753901e739723106ce471408a77829358` |

`matrix` still has 2 stack accesses and a smaller wall gain: once the `mul` home pool is full there are still
spills (estimated 1, measured 2), and `main` is a non-leaf function that does not enter the new path.
All the gain is concentrated in the three target hot loops; the other 5 cases behave unchanged.

### 0.2 Measured results after landing (non-leaf allocation, 2026-12-13)

Non-leaf allocation extends allocation from leaf functions to all functions: non-leaf functions additionally open 9 callee-saved
registers `x19..x27`, and only values whose ranges cross a `Call`/`Syscall` must live in callee-saved registers;
other values keep using the 8 caller-saved ones. The callee-saved registers actually used are saved and restored by the backend in the
prologue/epilogue with the existing `stur/ldur`, the save slots sit at the bottom of the frame, and the assembler
is unchanged.

| Item | Result |
|---|---|
| Stack accesses in the hot loop (DISASM counts) | `main:L1` of arith/bits/branch/calls → 0; the `fib` body → 0 (the whole function keeps 6 ABI save/restore) |
| Whole-program wall (against the default baseline) | arith **−32.7%**, branch **−14.9%**, calls **−19.4%** |
| list / matrix / strscan | leaf functions, already covered by leaf-function allocation, unchanged by non-leaf allocation (0 / 2 / 0) |
| bits / fib | improved only slightly (call/latency bound, target not met) |
| Default path (without `--opt`) | behavior and golden unchanged; the compiler binary hash moves with the source |
| Default arm64 three-generation hash | `670eb727910c29ca26d1b8e0ac77d950cc39e5e3c820031afc67f39a0d827a1a` |
| `--opt` self-host hash (current, `compiler/main.zcr` three generations) | `01af2836b364e072d7ebdb36c78b836de003d9148729bf4d4fae2ac314d63606` |

**Known shortfall**: the wall time of `bits` and `fib` only drops by a few percentage points. Their fixed cost is in
call/dependency latency rather than stack access, which register allocation alone cannot eat. This is a deliberate partial
miss: the C-semantics tests and the protected leaf-function cases do not regress, so there was no rollback.

### 0.3 Companion to address induction: spill cost (2026-12-13)

Linear scanning used to "spill the range that ends latest, and parameters did not take part in the candidates". Address induction moved the address chain out of
the loop, so the address values must stay in registers across the whole loop; the old rule sacrificed them first, then the accumulator,
so the `matrix` inner loop turned into stack traffic, with a net gain of 0 (15.3 ms versus 15.3 ms).

The victim is now chosen by **weighted use count**:

- Loop depth: ranges covered by back edges are accumulated in a difference array; the weight = 16^depth. With no trip count,
  16 is a static approximation (inner and outer levels commonly differ by an order of magnitude).
- Candidates: live ranges with a strictly lower weight; ties break toward the one ending later (the freed register is used for longer).
- Parameters `pN` also take part in the candidates: they may be used once in the outer loop and hold a register for the whole function.

The `matrix` inner loop drops from 22 instructions (including 8 stack accesses) to 8 pure-register instructions: two addresses,
the accumulator, the counter, two loads, a multiply and an add. `matrix` opt/def drops from 15.3 ms to
11.9 ms (**−22.8%**); the other cases stay within noise (bits +3.1%, strscan −1.0%).
The total spill count rises from 100 to 121: parameters and outer cold values now spill, deliberately; the hot loop's
cost is pinned by the bench, so the total spill count is no longer the measure.

### 0.4 Read-modify-write fix for block-level liveness (2026-12-13)

A real bug was found during self-hosting: compiling `compiler/as.zcr` with `--opt` and handing the same matrix IR to
`ra_plan` in the probe:

```
--opt               spill=7
--opt --no-regalloc spill=4
```

The root cause is in `ra_scan`: block-level use/def records `def` first and `use` after. For a **read-modify-write of one instruction** like `t = t + x`,
**the same instruction reads and writes**, `ra_use` saw "this block already defines it" and dropped the read. On a loop back edge
the `t` (for example the `dep` in `ra_plan`) was then judged dead, and the register was reused by a later short temporary,
so the next iteration read an overwritten value. The **instruction-level** live set of `ra_xfer` already used this order
(clear `def` first, then set `use`); the block level here was not aligned with it.

Fix: `ra_scan` changes to **use before def** (the actual arguments of a `Call` also come before the dst).
The `--opt` probe returns to `spill=4`, matching `--no-regalloc`; the full `--opt` compiler
produces byte-identical matrix output to the default compiler, and the three-generation self-host converges. The regression lives in
`tests/regalloc.sh [4b/6]`: the same `ra_probe` is compiled with `--opt` / `--no-regalloc`
separately, and the spill of matrix.mul is required to be the same.

This bug also explains why it only showed up before when "the compiler compiled itself": ordinary user loops
have read-modify-write values that are usually still used after the loop, so their live ranges cover the later short temporaries; the pass's
`dep = dep + wdf[i]` is one of the few shapes that "reads at the back edge and is not used after the loop".

---

## 1. Evidence: what real IR looks like---

## 1. Evidence: what real IR looks like

### 1.1 The three target functions

`list.walk` (loop body L2/L4/L5):

```
L1:
  t1 = t0 != 0
  br t1, L2, L3
L2:
  t2 = load[t0 + 0]      # p.val
  t3 = load[p1 + 0]      # out.sum
  t4 = t3 + t2
  store[p1 + 0] = t4
  ...
  t9 = load[t0 + 8]      # p.next
  t0 = t9                # ← second definition of t0
  jmp L1
```

`strscan.scan` has two classes of redefinitions:

* Loop variables: `t0` (`i`, defined once at L0 and incremented at L17) and `t1` (`inword`,
  L0=0, L15=0, L18=1);
* The join of short-circuit `||`: `t11` (L6=1 / L7=`t12 != 0`, read at L8),
  `t13` (L9/L10 → L11), and `t15` (L12/L13 → L14).

All of `matrix.mul`'s redefinitions are loop-carried: `t0` (i), `t3` (j), `t6` (k),
and `t7` (s).

Statistics (prototype `estimate.py`):

| Function | definitions | distinct `tN` | redefined `tN` | blocks / joins |
|---|---:|---:|---|---|
| `walk` | 11 | 10 | `t0×2` | 6 / 2 |
| `scan` | 26 | 20 | `t0×2, t1×3, t11×2, t13×2, t15×2` | 20 / 7 |
| `mul` | 32 | 28 | `t0×2, t3×2, t6×2, t7×2` | 10 / 3 |

Key observation: **every redefinition lands exactly where storage must be shared**.
A loop variable's back edge means the next iteration reads the position the previous one wrote; a short-circuit join means
both paths write and then read at the same point. Splitting them into different vreg still requires merging at the back edge/join
(phi or a copy), which does not shorten any live range.

### 1.2 Why the backend's "one slot + reverse scan" cannot serve as the allocator directly

The slot model of `backend.zcr`:

* `kadd(tag, num)` returns immediately when `kfind(tag, num) >= 0` -- so **one name
  always has exactly one slot** (`backend.zcr:127-140`);
* `kfind` scans the table from the tail and returns on a hit. Because `kadd` does not allow duplicates, this backward scan
  is really just a linear table lookup, not "shadowing";
* `collect_slots` numbers the slots in the order "parameters → the dst/operands in instruction order";
* `am_inst` reads a slot, computes and writes a slot for each instruction, and only uses the x0 cache within a block to save the adjacent
  store→reload.

The problem with this model is not "reading the wrong definition" but **that it treats a name as a storage location**. If you
copy it as "one name, one register", `walk` needs 12 registers and `mul` 31 --
the hardware does not have them. Names whose **live ranges do not overlap must share a register**, and that needs liveness.
The slot model never reuses anything (the stack is cheap and slots are unlimited), so it has no liveness at all; the x0 cache
is invalidated at every label precisely because it does not know "who wrote this slot on another path".

The other way around: as long as the allocator keeps the "one name, one home" semantics, **all definitions of the same name
naturally write the same home**, and uses read the same home -- no need to know which definition reached.
The trouble of not being SSA only appears in the "per-def vreg" approach.

### 1.3 Numbers: intra-block promotion is not enough

`breakdown.py` classifies the stack accesses of the hot loop by "whether the value is defined/used in only one basic block":

| case | hot region | stack accesses (model) | within the block | across blocks | within-block share |
|---|---|---:|---:|---:|---:|
| list | walk:L1 | 30 | 16 | 14 | 53% |
| strscan | scan:L1 | 58 | 30 | 28 | 52% |
| matrix | mul:L7 | 41 | 32 | 9 | 78% |

That is, even with intra-block promotion, `walk`/`scan` still keep nearly half and `mul` still keeps
the accesses of the loop variables `i/j/k/s` on the stack. Intra-block promotion equally needs an emitter that "uses registers inside the block
and stores them back on leaving the block" -- and what is really expensive in register allocation is **emission** (the ALU eating registers directly,
calls/returns/arguments, the spill path), not liveness. So
"starting with 2–4 callee-saved registers inside a block" of `spec/optimizer.md` §8.2 does not pay;
do the function-level name allocation directly, so that analysis and emission are each written once.

---

## 2. Comparing the approaches: (a) per-def vreg vs (b) full SSA

### 2.1 (a) per-def virtual registers

Approach: give every instruction's dst a unique vreg (`t5#17`), bind every use to a set of vreg
using reach-defs; before linear scanning, merge the "definitions that meet at the same use" with union-find
(no phi insertion, no extra copies).

The prototype is implemented (the `vreg` mode of `regalloc.py`). Result:

* **On the 8 benches, every operand's "register/stack-slot" decision matches the name allocation exactly**;
* Among the compiler's own 397 functions, only 3 (`ir_lex`, `ld_norm`, `opt_func`)
  differ in the decision for 2–11 operands -- coming from a few "isolated dead definitions" being split apart, which has a
  marginal effect;
* Range counts: `list` 157 vreg / 161 names, `strscan` 177/180, `matrix` 190/194;
  **The range counts are nearly identical**, because the definitions split apart are merged again at the joins.

Cost: CFG + forward reach-defs (set semantics, including kill/gen) + the binding of every use +
union-find. In zincar that means "the reach-def set at every point" or an equivalent bitmap,
one layer more than liveness. The gain: it cannot be measured on the target IR.

Correctness risk: if one use is bound wrongly, the allocator binds a value of an old definition to a new register;
this kind of error does not change the IR, only the assembly, and `ir/interp.py` cannot catch it. It must be pinned down by
the `--no-regalloc` A/B and the full test suite.

### 2.2 (b) Full SSA

Approach: dominator tree → phi at the joins → renaming → linear scanning → inserting copies on leaving SSA and
coalescing. phi exists only as an internal structure of the pass and is not written into the text IR.

Cost: the dominator tree, phi insertion, renaming, critical edges, the copy insertion/merging of leaving SSA;
in zincar (no hash table, fixed-size arrays) a whole set of data structures and capacity guardrails must be added. The gain:
the target functions each have only 2–7 joins, and after SSA-ification leaving SSA still requires inserting copies here,
while the name allocation has **zero copies** at these points. The correctness risk is highest (phi argument order, critical edges,
a single mistake in copy merging is a silent wrong value). There is no direct conflict with the frozen `ir/interp.py`
(because the IR text is unchanged), but there is no usable oracle either -- phi exists only in memory,
so the interpreter cannot see it.

### 2.3 Conclusion

| Dimension | (a) per-def vreg | (b) SSA | (a) degenerate name form (recommended) |
|---|---|---|---|
| Analysis cost | CFG + reach-defs + UF | dominator tree + phi + renaming + leaving SSA | CFG + liveness |
| Gain on the target IR | ≈ 0 (matches the name-form decisions) | ≈ 0 | — |
| Copies at the joins | needed (or forced to share a home after merging) | phi + leaving-SSA copies | 0 |
| Correctness risk | medium (binding) | high | low (conservative liveness) |
| Relation to the text IR | renamed internally, not printed | phi internally, not printed | no renaming |
| Relation to the interpreter | IR unchanged, no oracle | IR unchanged, no oracle | IR unchanged, no oracle |

**Recommend (a), but implemented as the degenerate "one vreg per name" form.** If some future
pass makes the repeated definitions of a `tN` no longer land on back edges/joins (for example after inlining blows up the temporaries),
the data of that time decides whether to introduce per-def splitting; introducing it now is just one more layer of risk.

---

## 3. Algorithm (implementation spec)

### 3.1 Unit and home

* Unit: each `tN` and each `pN` is an allocation unit. Slot numbering reuses the existing
  order of `collect_slots` (parameters first, then the dst/operands in instruction order);
  `home[slot] = register number | -1 (stack slot)`.
* Every definition of a name writes the same home, and every use reads the same home.
* Spill: `home = -1`, and the existing slot path continues to be used (`am_ld_slot` / `am_st_slot`).
* **IR is unchanged**: no `tN` renumbering, no Copy insertion, no instruction-order change.
  So `--emit=ir` and the interpreter are unaffected.

### 3.2 CFG

The function body is a linear list of instructions:

* Leaders: the first instruction of the function, every `Label`, and the instruction after every `Jump/Branch/Ret`;
* Basic blocks = the instructions between adjacent leaders (a Label belongs to the block it leads);
* Successors: `Jump` → the target; `Branch` → the two targets; `Ret` → none; otherwise fallthrough;
* A label → block index table (forward references are resolved once after the whole function has been scanned).

### 3.3 liveness

* `use(ins)`: the source of Copy; the two operands of Binop; the base of Load; the base and
  value of Store; the condition of Branch; the value of Ret; the actual arguments of Call/Syscall. Only `tN`/`pN` count,
  immediates do not.
* `def(ins)`: the dst of `Const/Copy/Binop/Load/Alloca/Global/Call/Syscall`.
  `pN` is treated as defined once at the function entry (and does not take part in kill).
* Block-level `use/def` is read before write; the fixed point:
  `live_in = use ∪ (live_out − def)`, `live_out = ∪ live_in(succ)`.
* The instruction-level `live_before[i]` is obtained by one reverse walk through the block: the range endpoints take it directly,
  and there is no need to scan the whole text again.
* Parameters: the range start of `pN` is the function entry (`-1`).

### 3.4 Ranges and linear scanning

* Name ranges: `start = min(definition index, first live point)`, `end = max(last live point,
  start)`.
  **The "first live point" must be taken**: on a loop back edge the header may use first and the latch define after,
  taking only the definition point would miss the header part, which would wrongly let two loop variables share a register.
* Sort key: `(start, end, slot_index)` -- stable, no hashing.
* Activity list: a range whose end point is `< the current start` expires; an end point `==` the current start still counts
  as overlapping (conservative; sharing requires strict non-overlap).
* Register assignment: take the lowest unoccupied number.
* Spill: the candidate is the live range with a **strictly lower weighted use count**; ties break toward the one ending later,
  and then, if still tied, toward the larger slot number. The weighted use count = every use times `16^loop depth` (the back-edge difference array
  computes the depth). With no trip count, 16 is a static approximation.
  * Parameters `pN` **take part in the candidates**: they may be used once in the outer loop and hold a register for the whole function;
    the old rule excluded parameters, so the `matrix` inner loop spilled the accumulator.
  * The bare read count is still not the main criterion: 4 uses on a cold path are worse than 1 use in the inner loop; the depth weight is exactly
    what separates the two.
  * No range splitting: a value that is swapped out lives in a stack slot for the whole range, so only the lower-weight
    value is sacrificed, keeping the hot loop variables in registers.
* Peak pressure: the size of the activity list. The prototype peaks at 7–9 on the 8 cases.

### 3.5 Determinism

* Every sort has a total-order key (start/end/slot index), with no hashing and no iterator order;
* The tie-break rule for spill victims is fixed in writing;
* The allocation result can be compared byte for byte with a text dump (`slot → reg|-1`).

The prototype `check.py` verified on 568 functions: the CFG edges are legal, every use has a reach definition
(i.e. there is no uninitialized read), and repeated analysis decisions for the same input are identical entry by entry.

---

## 4. Backend integration (arm64 first)

### 4.1 The existing slots and the home table

`am_ldv(g, reg, tag, num)` / `am_svd(g, dst, reg)` already obtain the slot index through
`kfind(g, tag, num)`. A new `home` table is added (`VAL_MAX` entries,
`alloc(VAL_MAX * 8)`, the same order of magnitude as the existing reference-count table in `am_emit_module`):

```
home[i] = -1       → stack slot (keeps the existing ldur/stur)
home[i] = k        → the k-th entry of the register pool
```

`kfind` still owns name → index; **no second name table is added**, to avoid "two sources of truth".

### 4.2 Emission rules (the new path `am_inst_rg`)

The default path (without `--opt` / `--no-regalloc`) keeps using the existing `am_inst`, unchanged byte for byte.
The allocation path creates a new instruction loop that emits by home, reusing the existing `am_mov_imm`,
`am_ld_slot`, `am_st_slot`, label/symbol output, and the epilogue:

| IR | emitted after allocation (rd/ra/rb are the home registers; `S(x)` means x is spilled) |
|---|---|
| `Const t0 = K` | `mov rd, #K`; if rd is spilled → `mov x0,#K; stur x0,slot` |
| `Copy t0 = t1` | `mov rd, ra` (0 instructions when rd==ra); if either side is spilled, the old path |
| `Binop t0 = a op b` | one `op rd, ra, rb` (comparisons: `cmp ra,rb; cset rd,cond`; `%` uses x2: `sdiv x2,ra,rb; msub rd,x2,rb,ra`; `u64.ushr`/`u64.udiv`/`u64.urem`/`u64.ult`: `lsrv`/`udiv`/`udiv x2`+`msub`/`cmp`+`cset lo`); a spilled operand is loaded into x0/x1 first |
| `Load t0 = load[t1 + k]` | `ldr rd, [ra, #k]` (width 1 uses `ldrb wd`; when k is not a scale/range match, `mov x9; add` first) |
| `Store[t1 + k] = t2` | `str rb, [ra, #k]` |
| `Branch cond, L1, L2` | `cbnz rcond, L1; b L2`; a spilled cond is loaded into x0 first |
| `Jump L` | `b L` |
| `Call t0 = f(a...)` | actual arguments → `x0..x7` (`mov` from the home, or a load when spilled; from the 9th on, the existing stack arguments); `bl`; the return value `x0 → home` (`mov` or `str`) |
| `Syscall` | as above, the number in `x16`, `svc`, `cneg`; the return value → home |
| `Ret v` | `v → x0` (`mov` or a load); the existing epilogue |
| `Alloca/Global` | computed into x0 with the existing method first, then `x0 → home` |

Notes:

* ALU targets write the home directly, **no longer "compute into x0 and then store"** -- this is the main source of the reduction in static instructions.
* An immediate can be an operand directly in `add/sub/and/...` (`add rd, ra, #K`);
  an immediate comparison still needs a `mov` into scratch.
* The load/store of a spilled value uses `x0/x1` as scratch; address construction uses `x9`.
* The x0 cache / "no store for a single use" is kept only on the default path. The allocation path does not reuse it:
  its gain has already been covered by direct operands, and keeping it would only make the two rules interfere with each other.
* `%` now uses `x2`; the register pool must avoid x0/x1/x2/x9.

### 4.3 Landing the parameters

After the prologue, before L0:

* If the home of a parameter `pN` is a register: `mov rhome, xN` (`N<8`); for `N>=8` it is loaded from the stack argument
  and then `mov`.
* If the home is a stack slot: the existing `am_st_slot(g, am_argreg(i), off)` is used.

Landing the parameters must happen before any instruction; a parameter is "defined" once at the function entry and is read-only afterwards.

### 4.4 Non-leaf prologue/epilogue and the ABI (implemented)

The implementation uses callee-saved `x19..x27` (9 of them) and does not use `x28`:

* `x29` is FP, `x30` is LR and `sp` is left alone; `x18` is reserved by Apple and **cannot be used**;
  `x0-x17` are all caller-saved, of which `x8` (indirect return) and `x16/x17` (IP0/IP1)
  may be a home only in the leaf-function increment, and are not used by non-leaf functions.
* Only the registers **actually used** are saved: each is stored into the save area at the bottom of the frame with `stur xR, [x29, #off]`,
  and the epilogue restores it with `ldur` before the `Ret` (including early returns). There is no generalized `stp/ldp`,
  and the assembler is unchanged: the save area uses `x29`-relative addressing, and the existing `stur/ldur` encodings are enough.
  The cost is two instructions per register, and the gain only affects the function entry/exit, not the hot loop.
* The `frame` is 16-aligned; the slots of every name stay in the frame (not compressed), and the slots of register homes
  stay empty, so the spill path is exactly the old path. The save slots sit at the bottom of the frame.
* Only values whose ranges cross a `Call`/`Syscall` live in callee-saved registers; values that do not cross a call live
  in caller-saved ones, saving the save/restore. A call site does not spill (the callee saves and restores the caller's values).
* syscall: `svc` only guarantees the caller-saved ones; `x19..x27` are preserved by the kernel (Apple ABI).
  `tests/regalloc.sh` covers this assumption with a non-leaf function that crosses a syscall.
* Return: the callee-saved registers are restored before the `Ret`, then the existing `mov sp,x29` →
  `ldp x29,x30` → `ret`.

### 4.5 x86-64

The same algorithm, a different pool: among the callee-saved registers `rbp` is FP, so `rbx, r12, r13, r14,
r15` are available (5 of them) plus a spill at the call site; `rsp` is 16-aligned; the clobber of `syscall` differs from arm64.
Non-leaf allocation first landed on arm64; the analysis part is target-independent (it lives in `compiler/regalloc.zcr` and has no
target concepts), and the x86-64 SysV backend now shares the planner as described at the top of this document.

### 4.6 Capacity and "best effort"

The optimizer must not make a program that could be compiled unable to compile:

* The home table is fixed-size at `VAL_MAX` (8192); when it is exceeded, the **whole function falls back to the old path**, without an error.
* The liveness bitmap: `ceil(nslots/8)` bytes per block, with a copy each of `live_in`/`live_out`.
  If `nblocks * nslots` exceeds the budget (for example 8 MiB), it falls back. Measured: the largest function in `zincar.ir` has
  543 instructions and ~200 blocks; the largest leaf function has 168 instructions and 64 blocks.
* A range count over `VAL_MAX` also falls back.
* Fallback only affects performance, not correctness; the diagnostic only appears in a debug switch like `--regalloc-stats`
  (optional).

---

## 5. Switches and the product path

* Optimization: the switch of `spec/optimizer.md`, including the intra-block constant
  propagation + DCE passes and register allocation, is **on by default**. `--no-opt`
  disables the optimizer and selects the literal/unoptimized IR and assembly path;
  `--opt` remains accepted as a compatibility/idempotent flag.
* `--no-regalloc`: **for debugging only**, so that "the two landings of the same IR" can be A/B compared.
  It disables allocation only while keeping the other optimization passes; it is not a language feature and does not enter the goldens.
* No change at all to `--emit=ir`: register allocation happens in the backend, and the IR text is completely unchanged.

---

## 6. The first increment (leaf-function allocation, exact scope)

> Historical record: this section is the landing scope of leaf-function allocation. Non-leaf allocation has already extended it to all functions on the same
> `regalloc.zcr` (see §4.4, §7.2), so the "only leaf functions" here
> is no longer the current behavior.

### 6.1 Scope

* **Leaf functions only**: the body has no `Call` and no `Syscall`.
  The three target functions `walk`/`scan`/`mul` are all leaf functions; `main` is not.
* Register pool: `x8, x10, x11, x12, x13, x14, x15, x16` (8 of them).
  `x9` stays as scratch for address and slot access; `x17` and `x18` are not used.
  (`x16` is the syscall-number register/IP0, but a leaf function has neither a syscall nor a call,
  so it can safely be a home; this is guaranteed by the definition of "leaf".)
* All spills go through the existing stack slots; parameter landing, Alloca/Global, Ret and the spill path all follow §4.
* No callee-saved registers are saved, and the prologue/epilogue and the assembler are unchanged.
* Non-leaf functions **do not enter the new path at all**, and their output is byte-identical to the old `--opt`.

### 6.2 Where the code lands

| File | Change |
|---|---|
| `compiler/regalloc.zcr` (new) | `ra_eligible(f)`: the leaf-function check; `ra_plan(g, f)`: reuses the slot indices of `collect_slots`, builds blocks/liveness/ranges/linear scanning, fills `home[]`; capacity guardrails plus fallback. It includes only `ir.zcr` and has no target concepts. |
| `compiler/backend_arm64.zcr` | `am_func`: when `--opt`, `ra_eligible` and a successful `ra_plan` all hold, it goes through `am_inst_rg`; otherwise the old `am_inst`. `am_rname(k)` maps 0..7 to the 8 register names. |
| `compiler/backend.zcr` | only the shared `collect_slots`/`kfind` (already there); no target logic is added. |
| `compiler/main.zcr` | parses `--no-regalloc`; `if (do_opt) { put64(h + 144, 1); }` (`h+136` is the target, `h+120` the mapping), `put64(h + 152, do_regalloc)`. The backend reads it with `get64(g)`. |
| `tests/` | adds `tests/regalloc.sh` (see §6.3) and does not change the existing goldens. |

The analysis part is target-independent; the emission part was written for arm64 first. Non-leaf allocation has since wired non-leaf functions into
the arm64 emitter, and the x86-64 SysV backend now shares the planner.

### 6.3 Acceptance tests (executable)

**A. The default path is byte-identical**

```sh
PY=python3.12 ./tools/bootstrap.py           # the three-generation sha256 is still 670eb727910c29ca…
./test.sh                                     # all green
# the goldens of tests/codegen.sh / asm.sh / driver.sh are unchanged (the scripts compare them themselves)
```

**B. The new path behaves the same**

```sh
B=.build/bootstrap/macos-aarch64
OLD=${OLD:-/tmp/zincar1-before}       # the zincar1 built before the change (the A/B baseline)
# 1) turning allocation off = fully back to before the change: the new --opt --no-regalloc .s must be byte-identical to the old --opt
# 2) turning allocation on: the .s of the three target cases differs from the off case (a difference is expected, not a failure)
for c in arith bits branch calls fib list matrix strscan; do
  $OLD       experiments/bench/$c.zcr --target=macos-aarch64 --opt > /tmp/old.$c.s
  $B/zincar2   experiments/bench/$c.zcr --target=macos-aarch64 --opt --no-regalloc > /tmp/norg.$c.s
  cmp -s /tmp/old.$c.s /tmp/norg.$c.s || echo "FAIL $c: --no-regalloc changed the old output"
  $B/zincar2   experiments/bench/$c.zcr --target=macos-aarch64 --opt > /tmp/rg.$c.s
  cmp -s /tmp/rg.$c.s /tmp/norg.$c.s && echo "note $c: allocation did not take effect (list/strscan/matrix should differ)"
done
```

The more important differential comparison is **behavior**, not assembly:

```sh
# 8 cases: stdout + exit code must match (--opt / --opt --no-regalloc / the old zincar1)
bin/zincar run experiments/bench/run.zcr --raw -- --rounds=15   # the stdout/exit differential comparison of the existing script
# additionally compile with the new zincar2 and compare the 8 artifacts directly
```

**C. Static effect (hard gate)**

Count the `ldur/stur` of the three hot loops with the counting method of `experiments/bench/disasm.py` (or
  the `--asm` column of `regalloc_proto/estimate.py`):

```
list  walk:L1   19 → ≤2
strscan scan:L1 36 → ≤2
matrix mul:L7   15 → ≤3
```

This is hard evidence that "the stack access of at least one target IR clearly decreases"; the prototype estimate is 0 / 0 / 1.

**D. Wall time**

```sh
bin/zincar run experiments/bench/run.zcr --raw -- --rounds=15
```

* The medians of `list` and `strscan` do not slow down by ≥15% (the targets are 15–20% faster);
* `matrix` does not slow down, the target being ≥15% faster;
* The other 5 cases must not be more than 5% slower than the baseline (the leaf-function increment has almost no effect on them,
  they are expected to stay within noise).

**E. Self-hosting and determinism**

```sh
$B/zincar2 compiler/main.zcr --opt > /tmp/zincar3.s
$B/zincar-as /tmp/zincar3.s > /tmp/zincar3; chmod +x /tmp/zincar3
$B/zincar3 compiler/main.zcr --opt > /tmp/zincar4.s
cmp /tmp/zincar3.s /tmp/zincar4.s          # the assembly converges under --opt
/tmp/zincar3 examples/fib.zcr --target=macos-aarch64 > /tmp/fib.s
$B/zincar-as /tmp/fib.s > /tmp/fib; chmod +x /tmp/fib; /tmp/fib; [ $? -eq 55 ]
```

Record the three-generation sha256 under `--opt` as the **new baseline** (the intra-block optimization baseline will move because
this path changed; this is a deliberate rebaseline, not a bug).

**F. Self-check of the analysis layer**

```sh
python3.12 experiments/regalloc_proto/check.py /tmp/regalloc-ir 8
```

The prototype has passed: 9 IR files (8 benches + `zincar.ir`), 568 functions and 9030 values;
no uninitialized read, and the name/vreg decisions match exactly on the 8 benches.

### 6.4 If C/D does not meet the target

Keep only `compiler/regalloc.zcr` and the `--no-regalloc` infrastructure, without wiring it into the product path;
do not turn `--opt` on by default; do not update the goldens/hashes. This is the "keep the capability only" branch of register allocation,
matching the treatment in `spec/optimizer.md` §4.3.

---

## 7. Acceptance metrics (8 cases, prototype data)

### 7.1 Leaf-function allocation (8 caller-saved, implemented)

The instructions/stack accesses of the real `.s` (the `DISASM.md` counting method) and the estimates. **Measured after landing** (see
§0.1): list `19→0`, strscan `36→0`, matrix `15→2`; the estimates are basically on target,
`matrix` is 1 instruction above the estimate (the `mul` home pool is full, leaving a spill).

| case | hot region | IR instructions | real .s instructions | real ldur/stur | estimated instructions | estimated stack accesses |
|---|---|---:|---:|---:|---:|---:|
| arith | main:L1 | 13 | 34 | 13 | 34 | 13 |
| bits | main:L1 | 15 | 32 | 14 | 32 | 14 |
| branch | main:L1 | 13 | 31 | 11 | 31 | 11 |
| calls | main:L1 | 15 | 38 | 15 | 38 | 15 |
| fib | the whole `fib` function | 12 | 26 | 8 | 26 | 8 |
| **list** | **walk:L1** | 20 | 50 | 19 | **21** | **0** |
| **matrix** | **mul:L7** | 21 | 39 | 15 | **25** | **1** |
| **strscan** | **scan:L1** | 57 | 113 | 36 | **69** | **0** |

For the non-leaf functions (arith/bits/branch/calls/fib) the "estimated" column is the real value: they do not enter
the new path, and not a single word changes. The "estimated" column of the three target rows is a cost model, and
  the hard gate is the real `.s` count of §6.3 C.

The non-leaf functions such as `main`/`fib`/`bits` still took the old path in leaf-function allocation; after non-leaf allocation they
also enter the new path (see §7.2), and the fact that the gain is concentrated in the three leaf-function hot loops is unchanged.

### 7.2 Non-leaf allocation measured (all functions + callee-saved)

Measured on the 8 cases after non-leaf allocation (`--opt`, counting the stack accesses of the hot loop with the DISASM method):

| case | hot region | stack accesses after non-leaf allocation | whole-program wall (against the default baseline) |
|---|---|---:|---:|
| arith | main:L1 | **0** | **−32.7%** |
| bits | main:L1 | **0** | improved only slightly |
| branch | main:L1 | **0** | **−14.9%** |
| calls | main:L1 | **0** | **−19.4%** |
| fib | the whole `fib` function | **0** (the whole function keeps 6 ABI save/restore) | improved only slightly |
| list | walk:L1 | 0 (leaf function, already covered by leaf-function allocation) | unchanged |
| matrix | mul:L7 | 2 (leaf function, already covered by leaf-function allocation) | unchanged |
| strscan | scan:L1 | 0 (leaf function, already covered by leaf-function allocation) | unchanged |

`bits`/`fib` are a known partial miss: the fixed cost lies in call/dependency latency, which register allocation
cannot eat. Recorded honestly, not counted as meeting the target.

The prototype estimate for whole-function allocation (historical reference, to show the ceiling):

| case | names | vreg | spills (name/vreg) | peak | baseline stack accesses (model) | after name | hot-loop stack accesses (name) |
|---|---:|---:|---:|---:|---:|---:|---:|
| arith | 131 | 128 | 0 / 0 | 7 | 253 | 2 | 0 |
| bits | 148 | 145 | 0 / 0 | 7 | 288 | 2 | 0 |
| branch | 176 | 172 | 0 / 0 | 7 | 361 | 2 | 0 |
| calls | 163 | 157 | 0 / 0 | 7 | 295 | 4 | 0 |
| fib | 132 | 128 | 0 / 0 | 7 | 243 | 2 | 0 |
| list | 161 | 157 | 0 / 0 | 7 | 317 | 2 | 0 |
| matrix | 194 | 190 | 1 / 1 | 8 | 386 | 8 | 1 |
| strscan | 180 | 177 | 0 / 0 | 8 | 367 | 2 | 0 |

("spills" counts every name in every function; for the target functions themselves: `walk` 12 ranges 0 spills,
`scan` 23 ranges 0 spills, `mul` 31 ranges 0 spills. With 10 callee-saved registers
`matrix` also has 0 spills.)

### 7.3 The compiler itself (self-host capacity)

`compiler/main.zcr --emit=ir`: 397 functions and 16167 IR instructions.

* 132 leaf functions, 1581 IR instructions (9.8%); with 8 caller-saved registers **0 spills**;
* Across all functions with 10 callee-saved registers, the name mode has **22 spills** (397 functions, an average of 0.055
  per function; the two modes together 44), peak pressure 10.

This shows that 10 callee-saved registers are enough for self-hosting. Non-leaf allocation actually used 9
(`x19..x27`), still with capacity headroom; the leaf-function increment has a small gain on self-hosting and a small risk as well.

---

## 8. Risks (listed honestly)

### 8.1 The backend regalloc has no IR-level oracle

`ir/interp.py` only knows IR; register allocation happens after IR, so the interpreter cannot see the home.
So correctness can only rest on:

* The old `zincar1` compiling the same input, A/B on stdout/exit code;
* A **behavioral** differential comparison of `--opt` against `--opt --no-regalloc` (a different assembly is expected);
* The full test suite (200 arguments, stack arguments, syscall, alloca, recursion);
* Hand-computed boundaries: the register pool being exhausted, spills, 16-byte alignment, callee-saved restoration,
  the x2 of `%`, the `x0` return value, and the x16/x0 of a syscall.
* The three-generation hash only proves determinism, not correctness (`ARCHITECTURE.md` Trust Anchor).

Leaf-function allocation minimized the ABI risk with "leaf functions + caller-saved + no calls";
after non-leaf allocation extended it to Call/Syscall/callee-saved, `tests/regalloc.sh` uses non-leaf,
early-returning, call-chain and syscall-crossing functions to pin the save/restore. **The emitter itself** (direct operands,
the spill path, parameter landing) is still a hand-written-machine-code-level risk and must be A/B tested case by case.

### 8.2 The boundary of the interpreter oracle (IR passes and the backend separated)

* The IR passes (intra-block simplification, inlining, constant folding, LICM, address induction) have an oracle: the optimized IR is fed straight to `ir/interp.py`;
* Register allocation **does not**. Do not assume allocation is correct because "the IR regression passes".
  It is recommended to fix `--no-regalloc` as the backend debug switch and keep a
  dump format of `regalloc_proto` (slot→reg) for diffing.

### 8.3 Determinism / hashes / goldens

* Default-on: optimized IR/assembly and the three-generation hash are now the primary
  baseline; `--no-opt` preserves the literal/unoptimized path for A/B comparison.
* Changing an optimization pass deliberately moves the default baseline; record the new
  hash in the same commit and keep `--no-opt` convergence checked.
  Record the new `--opt` three-generation hash in the same commit, add structural/behavioral
  `--opt` assembly checks to the tests (generated golden snapshots were later retired), and
  **do not** silently bless an allocation bug.
* Every order inside the allocator is written as a total-order key; do not rely on any container iteration order
  (zincar has no hash table, so it just misses this pit; the Python prototype must not use `set` iteration
  order to make decisions either).

### 8.4 The assembler

* Non-leaf allocation **deliberately has no** generalized `stp/ldp`: the save area uses `x29`-relative addressing in the frame,
  with `stur/ldur`, two instructions per register, reusing the existing encodings completely. The gain only affects the function entry/
  exit, not the hot loop; a generalized `stp/ldp` is still an optional pure-performance change later.
* If `compiler/as_arm64.zcr` is changed later, verify the encoding with a hand-written probe plus `otool -tV`:
  `stp x19,x20,[sp,#-16]!`, `ldp x19,x20,[sp],#16`,
  and two non-contiguous register pairs (x19/x21).
* The precondition for x16/x17 to be a home in a leaf function is "no call, no syscall"; if a future
  `Global`/PIC stub or linker veneer enters the function body, this must be re-evaluated.

### 8.5 The implicit premise of the name semantics

* The allocator assumes "one name, one home", which matches the backend slot model; **if ever
  a pass represents the same `tN` as different logical values on different paths**, the premise breaks.
  The current frontend does not: repeated definitions come only from loop variables and short-circuit joins, both of which require shared storage.
  (This is also why per-def vreg has no gain now.)
* Conservative liveness: a range is taken as `[earliest definition/earliest live, last live]`, without cutting the hole of a "dead definition";
  the cost on these 8 cases is 0; do not bring in SSA first just to cut the hole.
* Parameters `pN` do not take part in the spill choice (§3.4); this is a heuristic, not a semantic requirement, but changing it
  means re-accepting with the stack-access counts of `matrix/strscan`.

### 8.6 Interaction with intra-block optimization / the default path

* Optimization runs by default and turns on the intra-block constant propagation + DCE pass and register allocation together.
  If register allocation has to be rolled back separately, `--no-regalloc` must have the semantics
  "allocation off only, other optimizations kept"; `--no-opt` disables the whole optimization path.
  Acceptance test B pins the `--no-regalloc` semantics.
* The `am_inst` of the default path is not changed by a single line; the new path is a separate function plus a selection point,
  which avoids dirtying the default artifacts.

---

## 9. The prototype and reproduction

`experiments/regalloc_proto/` (see its `README.md` for details):

| File | Role |
|---|---|
| `irparse.py` | read-only IR parsing |
| `regalloc.py` | CFG, liveness, linear scanning; the name mode plus the per-def vreg/reach-defs mode |
| `estimate.py` | ranges/spills/peaks/emission cost for the 8 cases; `--asm` calibrates against the real `.s` |
| `breakdown.py` | classifies the hot-loop stack accesses by within-block/across-block |
| `emit_demo.py` | the emission plan table of a single function |
| `check.py` | CFG/reach-defs/determinism self-check (568 functions) |
| `reproduce.zcr` | rebuilds `.ir`/`.s` in one step and runs the two reports |

```sh
PY=python3.12 ./tools/bootstrap.py
bin/zincar run experiments/regalloc_proto/reproduce.zcr --raw -- "$PATH"
```

The prototype **is not** the backend: `emit_demo.py` only prints the emission plan and does not produce an assemblable `.s`;
the cost model of `estimate.py` explicitly does not include the x0 cache / single-use omission of the current backend,
so the baseline stack-access count is 5%–25% higher than the real `.s`. The hard gate of acceptance C uses the **real `.s`**
count, not the model.

---

## 10. Open questions (to answer in the next round)

1. ~~The register pool of whole-function allocation: start with 10 callee-saved, or start with 8 +
   a spill at the call site?~~ **Decided (non-leaf allocation)**: 9 callee-saved registers `x19..x27`,
   zero moves at the call site; save/restore uses `stur/ldur`, and the assembler is unchanged.
2. ~~The final spelling of `--no-regalloc` and its test ownership~~ **Decided**: `--no-regalloc`,
   a standalone script `tests/regalloc.sh`, not mixed into the default goldens.
3. ~~Whether the leaf-function increment is worth releasing on its own~~ **Landed (leaf-function and non-leaf allocation)**: the leaf functions cover
   3/8 of the target hot loops (list +59% / strscan +38% / matrix +28%); across all functions
   it also takes arith −32.7% / branch −14.9% / calls −19.4%, with a partial miss on bits/fib.
4. The final rule of the spill heuristic: today "latest end first + parameter protection";
   if there is a spill with 9 callee-saved registers, re-evaluate "weighting by execution frequency/loop depth",
   but that needs real loop-nesting information (which `breakdown.py`'s natural loops already have).
5. Whether to compress the frame: the slots of the register homes still stay in the frame (the numbering is not compressed),
   which is simple but wastes stack; compression would change every slot offset, so it is left until allocation has stabilized.
6. The pool and the call-site spill strategy of x86-64; shared analysis, separate emission.
