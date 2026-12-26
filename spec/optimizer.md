# Optimization architecture (decision document)

> Status: **intra-block constant propagation + dead-code elimination are implemented** (`compiler/opt.zcr`, on by default; `--no-opt` disables the passes; `--opt` remains accepted);
> leaf-function register allocation (arm64) and non-leaf register allocation (callee-saved /
> call sites) **are both implemented** (`compiler/regalloc.zcr`, part of the same `--opt`,
> with `--no-regalloc` turning just that off). Inlining of single-basic-block leaf functions **is implemented**
> (`compiler/inline.zcr`, part of the same `--opt`, with `--no-inline` turning just that off); constant folding / algebraic simplification / power-of-two multiplication turned into a shift **is implemented** (`compiler/opt.zcr`,
> part of the same `--opt`); LICM, lifting pure Binop only, **is implemented**
> (`compiler/licm.zcr`, part of the same `--opt`, with `--no-licm` turning just that off); address induction **is implemented**
> (`compiler/ind.zcr`, part of the same `--opt`, with `--no-ind` turning just that off);
> function-level + intra-function dead code elimination **is implemented** (`compiler/dce.zcr`, `--no-dce` turning just that off).
> The matching register allocation now **picks the spill candidates by loop weight** (`compiler/regalloc.zcr`).
> Date: 2026-12-12 (register allocation, inlining, constant folding, LICM, address induction and DCE landed on 2026-12-13)
> Scope: which layer the optimizations live in, in what order they are done, and what the first increment is.
> Prototype: `experiments/opt_proto/` (implemented in zincar, see §7).
>
> **Current default (2026-12-25):** optimization is enabled by default across the
> compiler, public CLI, standalone native driver, `mkexe` and JIT paths. `--no-opt`
> selects the literal frontend/unoptimized path; `--opt` is accepted as a
> compatibility/idempotent flag. Earlier sections that describe the optimizer as
> "off by default" record the original rollout; tests and bootstrap baselines now
> pin the optimized default and use explicit `--no-opt` where they need the old
> literal path.

---


The optimizer also handles bounded forward-only leaf CFGs and multi-return
inlining. Return values still flow through the caller's original destination;
all cloned labels are fresh, and the original caller/module growth budgets
apply. LICM may reuse a matching stable integer computation in the same
preheader, but preserves a distinct destination if later code redefines the
earlier result.

Local value simplification tracks definition versions for copies. The
whole-function possible-one mask is a conservative OR over all definitions,
including loop back edges. Rewrites that change a multiply's upper 32 bits
require a single definition and exactly one read, which must mask off those
bits. Integer checks emitted by the frontend are not replaced by a weaker
source-level arithmetic contract.

Known-bits propagation performs two cheap forward scans, then switches to a
reverse-use work queue if more propagation is necessary. A transfer only
adds possible-one bits, so the queue reaches the complete fixed point without
a round cutoff. Version-checked copy aliases follow earlier definitions to
their actual root, rather than stopping after a fixed chain length.
Local CSE tracks operand and result definition versions in a block-local
hash table sized to eligible instructions. Reverse block analysis removes
overwritten pure definitions at any distance without an instruction-window
cutoff. The signed address displacement is checked for arithmetic overflow
and actual encoding range rather than imposing half-range limits.

LICM runs until no invariant move remains. Each move crosses a loop header
toward the preheader; hoisting a large immediate consumes an original
candidate. Address induction uses an iterative, cycle-checked expression DAG
with storage sized to the counted definitions, and a single indexed use scan
validates the complete chain. Its moves have the same finite ordering; the
inserted self-dependent address recurrence cannot itself be moved as a DAG.
There is no fixed expression depth, node count, or movement count cutoff.
Trapping division/remainder, nonlinear address expressions, ambiguous
definitions, and unsupported control flow still prevent transformation.

The adjacent-copy walk also composes integer add/subtract instructions with
one constant operand into a single affine operation `±x + c`, using the IR's
64-bit wrapping semantics. It requires an adjacent successor that either
overwrites the intermediate destination or is its only reader. Explicit
truncations, checks and control-flow boundaries remain separate instructions;
the rewrite cannot cross them. A long chain collapses in one walk rather
than requiring an optimization round for every composed pair.

After local/loop passes, `cfg.zcr` applies dominance-checked constants and
simplifies branches, unreachable blocks, trampolines and eligible joins.
It does not speculate loads, syscalls, division, or other possibly
observable operations. The object compiler's `--no-cfg` turns off only this
pass for differential investigation; optimized JIT uses it as well.

Dead-call elimination in `dce.zcr` proves a conservative subset of direct
calls both effect-free and terminating before discarding an unused result or
void call. A candidate must have only known non-trapping integer operations
and forward control flow ending in a return; each direct callee must itself
be proved. Loads, stores, allocation, division/remainder, floating operations,
syscalls, unresolved/foreign calls, backward branches and recursive call
cycles are not admitted to this proof. The analysis does not infer purity
for hosted C ABI modules. Like inlining, removing a call can reduce resource
use such as the final native stack reservation; the stack report describes
the resulting program. Whole-function use counts (including loop back-edges)
drive a deletion worklist, and another reachability walk removes callees
or data made unreachable by the optimization.


Interprocedural constant propagation computes monotone argument and result
facts over the direct call graph before rewriting any instructions. Metadata
is sized from the module's functions, parameters, and call edges, rather than
a fixed function or arity threshold. Unknown values, conflicting callers,
and unresolved recursive facts remain dynamic. Straight-line scalar leaves
also have a call-site abstract evaluator: constant actual inputs can expose
a constant result through a long call chain without copying function bodies
or waiting for every callee's module-wide summary. A known return value does
not prove a call is pure or terminating; the original call is still executed.
Hosted C ABI functions have external callers and are not specialized by this
closed-world pass.

A stronger straight-line proof also summarizes single-parameter leaf results
as `S*p0+C`, with `S` equal to -1, 0 or 1, using wrapping integer add/sub,
copies and constants only. It rejects unproved reads, branches, loads,
potentially trapping operations and every other effect. When inlining is
enabled, a proved summary can replace a dynamic direct call with one scalar
IR instruction rather than cloning a callee body. The existing reverse
call graph and work queue visit each affected caller once to coalesce adjacent
affine arithmetic. `--no-inline` keeps dynamic calls for diagnosis; constant
propagation remains active independently.

## 0. Conclusion

**The recommended approach is the hybrid one:**

1. **Semantics-preserving rewrites go into an IR pass pipeline**, placed after `cc_front` and before the backend.
   It consumes and produces the same 13-instruction IR, knows no target and adds no instruction.
2. **Register/stack-slot allocation and instruction selection stay in the backend**. The IR mentions no registers and no target.
3. The frontend keeps its current "translate literally, do not rewrite" (`spec/v0.md` §5).
   `--emit=ir` prints the result of the passes by default; `--emit=ir --no-opt` prints the literal frontend translation.

**The first increment (intra-block constant propagation + dead-code elimination, implemented)**: intra-block constant propagation + dead `Const`/`Copy` removal,
enabled by default (`--no-opt` keeps the literal path; `--opt` remains accepted). The prototype measured the `matrix` median about 6% faster
(§7), with the other 7 cases within ±3.3%. It does not touch register allocation and does no inlining.
The implementation lives in `compiler/opt.zcr`, called by `compiler/main.zcr` after `cc_front` by default;
`--no-opt` skips the passes. The historical unoptimized and `--opt` hashes below predate the default switch and are kept as rollout records.

**The biggest risk**: turning the optimization on by default moves the goldens, the assembly, the three-generation hash and the semantics
of `--emit=ir` at the same time, and afterwards it is hard to tell an "optimization bug" from an "expected change". It was first
introduced as an explicit switch, and the deliberate default-on rebaseline has now landed with `--no-opt` retained for the literal path.

---

## 1. Evidence: what the 8-case bench actually lacks

### 1.1 The numbers

`experiments/bench/RESULTS.txt` (median of 15 rounds, CPU user+sys, macos-aarch64):

| case | zincar ms | clang-O0 | clang-O2 | compiler/O0 | compiler/O2 |
|---|---:|---:|---:|---:|---:|
| arith | 182.51 | 204.30 | 85.07 | 0.89 | 2.15 |
| bits | 54.95 | 66.09 | 26.55 | 0.83 | 2.07 |
| branch | 90.47 | 89.11 | 45.68 | 1.02 | 1.98 |
| calls | 46.62 | 39.60 | 4.42 | 1.18 | **10.55** |
| fib | 54.35 | 56.06 | 29.45 | 0.97 | 1.85 |
| list | 60.06 | 39.60 | 8.71 | 1.52 | **6.89** |
| matrix | 24.02 | 21.00 | 12.62 | 1.14 | 1.90 |
| strscan | 47.66 | 30.96 | 12.77 | 1.54 | **3.73** |

How to read it:

- **zincar ≈ clang -O0 in 5 of 8**: arith, bits, branch, fib, matrix (0.83–1.14×).
  This shows that even though the backend does not assign a register to every value, the three local optimizations
  "small frames use `ldur/stur` directly, adjacent store→reload is elided, the x0 slot cache" have already pushed the fixed cost
  of sequential arithmetic/branches/recursion down to the same tier as -O0.
- **Worse than -O0 are strscan (1.54×), list (1.52×) and calls (1.18×)**.
- **Furthest from -O2 are calls (10.6×), list (6.9×) and strscan (3.7×)**.
  After subtracting the common startup base of about 1.9 ms, the pure-compute gap of `calls` is about 18×.

> **The latest snapshot** (2026-12-13, address induction + spill cost) is in
> [`experiments/bench/RESULTS-ind-2026-12-13.txt`](../experiments/bench/RESULTS-ind-2026-12-13.txt):
> `matrix` opt/def **−54.3%**, opt/O2 **0.94** (already faster than clang -O2); `list`
> −60.4%, `calls` −46.7%, `strscan` −39.2%. The table above is the baseline from before the IR optimization passes and is
> kept as a historical reference.

### 1.2 What exactly is missing

| Gap | Evidence (bench shape) | What happens today | The matching optimization |
|---|---|---|---|
| **Register allocation / stack-slot promotion** | every loop of list, strscan, matrix | one 8-byte stack slot per parameter/temporary; every IR is "read stack → compute → write stack". The comment in `backend_arm64.zcr` says it plainly: **no register allocation**, only two local optimizations | keep the loop variables, the most recently used values and the struct field pointers in registers; values that live across basic blocks use callee-saved |
| **Inlining small functions** | calls: the `g1/g2/g3/mix4` chain, `even/odd` calling each other | the arguments/return value are moved around on every call; -O2 inlines all these small functions, and even/odd can even be simplified into a parity test | inline single-basic-block leaf functions, then constant-propagate the arguments of the inlined body |
| **LICM / strength reduction / address CSE** | the `i*256`, `j*256`, `k*8` of matrix; the `p0+i` of strscan; the `/3`, `%13` of arith | repeated `imul` in the loop; the division still emits `idiv`-related instructions; the address of `buf+i` is recomputed every round | loop-invariant code motion, power-of-two multiplication turned into a shift, induction variable recurrence, `buf+i` address recurrence, constant division turned into multiply-add |
| **Aliasing / escape information** (an extension of item 1 to structs, deferred) | the `out.sum/max/count` of list, the `WC` field of strscan | three fields are loaded/stored every round; promotion is only safe when one can prove that `out` does not alias `p` | type / escape analysis, or conservatively promoting only "alloca'd in the function and never escaped" objects |
| **Bit-pattern recognition** (narrow gain, do it last) | the `pop16` of bits | -O2 turns it into a single `cnt` | popcount pattern recognition; it should not come before the general passes |

**Do not misread this**: the O2 ratio of `calls`/`arith` is inflated by the fixed input. clang -O2 can do whole-program constant propagation and
inlining on a fixed input; a real program reading from stdin/a file gets none of that information.
So these numbers are "the relative relation between the shapes" and "near the optimization ceiling", not "real programs are
10 times slower". Likewise, the 0.89/1.14 of compiler/O0 is not a significant difference.

---

## 2. The architectural question: which layer the optimizations live in

The two hard constraints today:

- `spec/v0.md` §5: "the frontend does one thing: translate the AST into IR entry by entry, **without any rewriting**."
  Optimization belongs to the IR-level passes, otherwise `--emit=ir` is no longer a literal translation of the source and diffs and snapshots lose their meaning.
- The backend (`compiler/backend.zcr` / `backend_arm64.zcr`): one stack slot per parameter/temporary,
  **no register allocation**. This is deliberate: it keeps bugs like "a call trashed the registers" from ever appearing.

Three options:

### A. A new IR pass pipeline

After the frontend produces the Module, a chain of passes runs in memory and then hands it to the backend or prints it.
The IR is still 13 instructions with the same text syntax; the passes add no instruction and know no target.

- Machine-independent, one implementation serves x86-64 and aarch64 alike;
- **The IR stays inspectable and round-trippable**: optimized IR prints through `compiler/irprint.zcr` and must stay valid;
- Determinism and structural checks are easy: off by default, with dedicated optimized checks when on;
- But global analysis on non-SSA IR takes extra work (reach definitions, dominator tree, loop recognition);
- Inlining copies function bodies, so it is bounded by `VAL_MAX`, the temporary limit and `IR_TEXT_MAX`.

### B. Everything in the backend (regalloc / peephole)

The IR does not change; the backend promotes stack slots to registers and does instruction selection at emission time.

- The IR is completely untouched and IR-level checks do not need to know about registers;
- The biggest single win (regalloc) hits list/strscan/matrix directly;
- But you have to write **two** of them (`backend.zcr` and `backend_arm64.zcr`), and bugs in the ABI/callee-saved/
  stack alignment have no independent IR-level referee;
- The assembly goldens change wholesale; the differences across targets can only be pinned down by A/B against the old `zincar1` and by hand;
- Machine-independent algebraic simplification placed here becomes duplicated logic in both backends.

### C. Hybrid (recommended)

The IR passes do the machine-independent semantic rewrites; the backend does the resource allocation and instruction selection. The boundary is fixed:

- The IR passes **must not** introduce new instructions and **must not** mention targets/registers;
- The backend **must not** change the IR semantics; it only decides "how the same IR lands on the machine";
- The frontend still translates literally; the passes are a separate stage.

### 2.1 Comparison by acceptance dimension

| Dimension | A IR pass | B backend | C hybrid |
|---|---|---|---|
| **IR waist stability** | the waist does not change; 13 instructions, the same syntax | the IR bytes do not change at all (stronger) | the waist does not change; the passes only transform, the backend only lands |
| **IR round-trip/inspection** | ✅ the optimized IR round-trips through `zincar-ir` | ❌ the register allocation is invisible in the IR | ✅ the IR part has a structural round-trip check; the backend part relies on native A/B |
| **Determinism/golden/hash** | no change when off; IR/asm/hash change when on | no change when off; asm/hash change when on, the IR golden does not | both change only under `--opt`; the default path stays byte-identical |
| **Self-hosting (the seed ladder)** | the passes are written in zincar; guard against artifacts exceeding `VAL_MAX`/`IR_TEXT_MAX` | the backend compiles itself, so a regalloc bug is copied into the next generation | the passes self-host per stage; the backend regalloc still needs an A/B against the old zincar1 |
| **Implementation cost** | one, machine-independent; but the IR analysis has to be written by hand | two backends, many ABI details | the largest total, but each layer only does what belongs to it |
| **Main beneficiaries** | arith/matrix/strscan (algebra, addresses, loops); calls relies on inlining | every loop: list, strscan, matrix; the argument moves of calls | all of them, distributed by stage |
| **Main risk** | silently changing semantics; wrong non-SSA analysis | register/calling-convention bugs with no IR-level oracle | both have to be maintained; the boundary is easy to blur |

**Conclusion**: choose C. This is not a "do a bit of both" compromise but a **division of labor by the nature of the problem**:
"can this expression be computed less often" is a semantic question of the IR; "which register does this value go into" is a resource
question of the backend. Putting the latter into the IR makes target concepts grow out of the waist; putting the former into the backend
makes every backend write the same algebraic rules.

### 2.2 The seams of the hybrid approach (they have to be written into the implementation)

- `opt_module(h)` is called after `cc_front` by default; `--no-opt` skips it.
- `--emit=ir` prints the IR after the passes **by default**; `--emit=ir --no-opt` prints the literal frontend translation.
  This preserves the "the literal translation is diffable" of §5 and the existing goldens.
- The output of the passes must stay parseable and round-trippable by `compiler/irprint.zcr` and the backends;
  as soon as a pass introduces a new instruction, that invariant is broken, so the first version introduces none.
- The backend only outputs `.cas`; `--opt` does not change the backend interface.
- The first version of the passes **does not assume** aliasing relations, does not move `Load`/`Store` and does no cross-function analysis.

---

## 3. Phased plan

The ordering principle: first build the pass infrastructure that can be switched off and tested; then take the single cut with the widest coverage
(stack-slot promotion / regalloc); finally do the inlining and loop optimizations whose gain is concentrated but whose analysis is complex.
Each stage originally kept the literal path byte-identical without `--opt`; the default-on rebaseline now makes the optimized path the default and preserves the literal path behind `--no-opt`.

| Stage | What changes | What stays the same | Main beneficiaries | Acceptance (8 cases + full suite + hash) |
|---|---|---|---|---|
| **Intra-block constant propagation + DCE** (**implemented**) | add `compiler/opt.zcr`; add `--opt` to `compiler/main.zcr`; an intra-block state table; dead `Const`/`Copy` removal | the literal frontend translation; the 13 IR instructions; the default IR/asm/hash; the IR round-trip | matrix (prototype −6.1%); the basic setup | the default path is all green and the hash does not change; the stdout/exit code of the 8 cases matches after `--opt`; the matrix median ≥5%; the others ≤5% slower; the opt IR round-trips; the `--opt` three-generation hash converges |
| **Leaf-function register allocation** (**implemented**): direct-operand emission | add `compiler/regalloc.zcr` (CFG + liveness + linear scanning); the `am_inst_rg` of `backend_arm64.zcr` uses the 8 caller-saved registers (x8, x10–x16, x9 scratch); only leaf functions without call/syscall | the IR bytes; the ABI/assembler; non-leaf functions stay byte-identical | the hot loops of list, strscan, matrix (stack accesses 19→0 / 36→0 / 15→2; wall +59%/+38%/+28%) | the default path is all green and the hash does not change; `--opt --no-regalloc` equals the old `--opt`; `tests/regalloc.zcr`; the opt self-host hash `50e631a9…` (at leaf-function allocation) |
| **Non-leaf register allocation** (**implemented**): callee-saved pool | the dual pool of `compiler/regalloc.zcr`: 8 caller-saved for leaf functions, 9 callee-saved (`x19..x27`) + 8 caller-saved for non-leaf functions; only ranges crossing a `Call`/`Syscall` are forced into callee-saved. `backend_arm64.zcr` emits Call/Syscall/Ret, saving and restoring the callee-saved registers actually used with the existing `stur/ldur`, without changing the assembler | the IR bytes, the default path and the goldens; the ABI/assembler are unchanged | the hot loops of arith/branch/calls → 0 stack accesses; wall arith −32.7%, branch −14.9%, calls −19.4%; list/matrix/strscan (leaf functions) unchanged; bits/fib improve only slightly (call/latency bound, a known shortfall) | the default path is all green and the hash does not change; `--opt --no-regalloc` equals the old `--opt`; the behavior of the 8 cases matches; an A/B against the old `zincar1`; `tests/regalloc.zcr`; the opt self-host hash `659bb9e1…` |
| **Inlining small functions** (**implemented**) | add `compiler/inline.zcr`: only inline a single basic block, leaf (no Call/Syscall/Alloca), with a single trailing Ret; the callee parameters are replaced directly by the call arguments, the tN are shifted into a new number range of the caller, and the return value is one Copy; the `--no-inline` debug switch. Budget: callee ≤24 instructions, ≤160 new per caller, ≤2048 per module, checking `VAL_MAX`/`TMP_MAX` | no new IR instruction; the literal frontend translation; the default path; byte-identical without `--opt` | calls, bits | calls opt/def **−51.8%**, opt/O2 7.78×→**5.90×**; bits −23.1%; the IR of the other 6 cases is the same as with `--no-inline` (calls 34→27, bits 30→29 calls); the behavior of the 8 cases matches; the full suite + `tests/inline.zcr` |
| **Constant folding + algebraic simplification + powers of two** (**implemented**) | the `opt_binop` of `compiler/opt.zcr`: folding two immediates of `+ - * & \| ^`; identity/zero elements (x+0, x*1, x*0, x&0, x&-1, x\|0, x^0, x<<0…); `x * 2^k -> x << k` (k=1..62) | no new IR instruction; the literal frontend translation; the default path; the folding of division/modulo/shift is left for later | matrix, arith | matrix opt/def −37.2%, opt/O2 1.29×; arith 1.40×; the behavior of the 8 cases matches; the full suite |
| **LICM** (**implemented**) | `compiler/licm.zcr`: back edge → loop range; only pure Binop is lifted (no `/` `%`); an operand may not be defined in the loop body and the dst may not be "read before written" inside the loop; recognize the `jmp/br` preheader; original 256-move budget now replaced by a finite fixed point | no new IR instruction; the literal frontend translation; the default path; byte-identical without `--opt` | matrix | the matrix inner loop has 1–2 fewer static instructions (L7 18→17, L9 one fewer); at the current load the wall clock stays within noise; the full suite + `tests/licm.zcr` |
| **Address induction** (**implemented**) | add `compiler/ind.zcr`: an affine analysis of `base + (i*N+k)*W` (the coefficient must be a constant and one side of the multiply/shift must be a constant); the chain is moved to the preheader and the loop tail does `p += W*step`; the address update is inserted **before** the induction variable update, otherwise the next scan would take the address update for the induction variable. The `--no-ind` debug switch. Only the addresses move, the load/store values are untouched | no new IR instruction; the literal frontend translation; the default path; byte-identical without `--opt` | matrix, bits | matrix opt/def **−22.8%** (11.9 vs 15.3 ms); bits +3.1%; strscan −1.0% (noise); the others ≤1%; the behavior of the 8 cases matches; the full suite + `tests/ind.zcr` |
| **Spill cost companion to address induction** (**implemented**) | `compiler/regalloc.zcr`: the back-edge difference array computes the loop depth, the weight = 16^depth; the spill candidates are chosen by **weighted use count** (ties break toward the one ending later), and the parameters pN also take part in the candidates | only the home choice changes, not the IR/ABI; `--no-regalloc` falls back to the old emitter | the matrix inner loop (the addresses/accumulator are no longer pushed onto the stack) | without this, address induction nets 0 on matrix: the address chain turns into stack traffic and the accumulator is still spilled. `tests/regalloc.zcr` relaxed the total spill count (cold values/parameters may spill), and the hot loop effect is pinned by the bench |
| **Function-level + intra-function DCE** (**implemented**) | add `compiler/dce.zcr`: reachability from `main` along `Call`; delete the unreachable function records and relink the `fns` chain; for the reachable functions also delete the dead temporaries that are **purely defined and unused in the whole function** (at most 8 rounds to collect the dead chains); finally delete the unused data symbols by the `Global` references of the reachable functions; `--no-dce` turns off both layers at once | no new IR instruction; the default path; byte-identical without `--opt` | the compiler itself and every small program that does `include "$RT"` (functions + strings/globals) | the compiler with `--opt`: 571→484 functions; the `--opt` assembly 1,459,373→**1,300,247 B** (−10.9%); the full `--opt` binary 295,668→**262,836** (−11.1%, including the later global-variable and LLVM backend code); 12 of the 19 `$RT` functions of hello are deleted; the full suite + `tests/dce.zcr` (including loop back edges) |
| **Aliasing/escape and popcount** (optional, not implemented) | needs type/escape information or pattern matching | the same | the struct fields of list; the popcount of bits | evaluated on its own; if the gain/complexity ratio does not meet the bar, it is not done |

**The release toolchain (the two-stage build of `bin/zincar`)**: the seed builds the base compiler (`zincar1.base`), which builds the optimized compiler (`zincar1`) and the optimized assembler (`zincar-as`),
where the optimized compiler uses the full `--opt`, and the optimized assembler is compiled by `seed1` with `--opt` and written out by `seed-as`. The optimized compiler is 262,836 B (−11.1%), the optimized assembler is 82,260 B (−17%).
The optimized compiler had previously fallen back to `--no-regalloc`, because the behavior changes when register allocation compiles the register-allocation pass
itself; the root cause was that the block-level use/def of `ra_scan` did def before use and dropped the read-modify-write
of `t = t + x`. After switching to use before def, the probe gives `spill=4/4` and the matrix artifact is
byte-identical to the default compiler. The regression is in [`regalloc.md` §0.4](regalloc.md) and
`tests/regalloc.zcr [4b/6]`.

### 3.1 The "do not" of each pass

- Do not do the constant folding "on the fly" in the frontend. Then `--emit=ir` is no longer a literal translation,
  and the structural expectations of `spec/v0.md` §5 and `tests/codegen.zcr` lose their meaning.
- Do not add a 14th instruction to the IR to represent registers or phi. Registers are a backend resource;
  phi should exist only as an internal structure of a pass and must not enter the text IR (`ir/README.md` §6 says explicitly
  that it is not SSA now, and that a mechanical conversion comes when there really is an optimizer).
- Do not make `--opt` on by default until inlining and the loop passes are stable and one deliberate
  golden/hash rebaseline is done.
- Do not let the passes emit text that their own IR reader cannot read back (for example putting an immediate into the base of
  `load[...]` or the condition of `br` -- the current parser rejects that, see §5.2).

---

## 4. The first increment: the exact definition of intra-block constant propagation + DCE (implemented)

> Implementation: `compiler/opt.zcr`; the entry is after `cc_front` and before printing/the backend in `compiler/main.zcr`,
> and it is called only with `--opt`. Off by default, with the default IR/asm byte-identical to the old path
> (the current default three-generation hash of macos-aarch64 is `670eb727910c29ca…`).
> The following 4.1–4.3 are the original design; 4.4 is the code location that actually landed.

### 4.1 The optimization

**Intra-block constant propagation + dead `Const`/`Copy` removal**.

- Scope: one basic block. The state is cleared when a `Label` / `Jump` / `Branch` / `Ret` is reached.
- State: `tN -> (tag, num)`, recording only the most recent **constant** definition inside the current block:
  - `Const`: `(0, immediate)`;
  - `Copy tN = immediate`: also recorded as a constant;
  - when any other instruction defines `tN`, the entry is cleared.
  - **No copy propagation between `tN`**: the alias goes stale once the source is redefined, which needs an invalidation dependency
    table; the first version does not take that risk.
- Rewrite: when an operand of a later instruction is a known `tN`, replace it with the known value.
  - arithmetic/`call`/`syscall` arguments / the value of a `store` / the value of a `ret`: an immediate is allowed;
  - the base of a `load`/`store`, the condition of a `br`: replace only with `tN`/`pN`, never with an
    immediate (this is the boundary of the current IR text parser, see §5.2).
- Removal: count the "times read" within the function (the dst does not count) and
  unlink the `Const`/`Copy` whose read count is 0 from the instruction list; repeat to a fixed point. Unlinking a `Copy` decrements the count of its source.
- **Not done**: constant folding, CSE, LICM, inlining, register allocation, cross-block propagation, moving memory accesses.

### 4.2 Why this one

- It depends only on local facts: no dominator tree, no SSA, and it cannot be wrong because of a loop back edge;
- It adds no temporary, no instruction and no change to the IR text syntax, so the output stays valid IR for `zincar-ir` and the backends;
- The prototype has already been verified on real benches: the repeated `256` constants of matrix and the
  constant arguments of `zcr_write_n(1, ...)` in the library can be cleaned away by it;
- It is the infrastructure for every later IR pass (state table, traversal, unlink, DCE, switch,
  opt golden), yet it is itself small.

### 4.3 Acceptance

The default path (without `--opt`):

1. The native strict/trust suite is all green; the structural expectations of
   `tests/codegen.zcr`, `tests/asm.zcr` and `tests/driver.zcr` stay byte-identical;
2. `sh tools/bootstrap.sh` converges on the three-generation sha256 and matches the default baseline recorded in this commit
   (`670eb727910c29ca…`);
3. The output of `--emit=ir` stays byte-identical.

The optimization path (`--opt`):

4. The stdout and exit code of the 8 bench cases match the baseline;
5. The `matrix` median of `experiments/bench/run.zcr --rounds=15` is at least 5% faster
   (the prototype is 6.1%); the other cases must not be more than 5% slower than the baseline;
6. The optimized IR round-trips through `zincar-ir`; native execution of `examples/*.ir` and the benchmark cases
   matches the unoptimized version;
7. `zincar1 compiler/main.zcr --opt` → `zincar2`, `zincar2 --opt` → `zincar3`,
   `sha256(zincar2) == sha256(zincar3)`; the fib compiled by `zincar3` exits with 55;
8. The same set of programs compiled by the old `zincar1` behaves the same as the new `--opt` artifacts.

If item 5 does not meet the bar, keep only the infrastructure and do not wire the pass into the product path; if any of items 4/6/7
fails, treat it as a semantic bug and do not merge.

### 4.4 Where the implementation lands (for the next subagent)

- `compiler/opt.zcr`: new, includes `ir.zcr`; it does not include the backend.
- `compiler/main.zcr`: parse `--opt`; call `opt_module(h)` between `cc_front` and `if (do_ir) print_module
  else be_emit`.
- `compiler/ir.zcr`: use only the existing `fn_head` / `ik` / `i_dst` / `i_next` /
  `vset` / `vtag` / `vnum`; do not change the IR format.
- The state table is allocated fixed-size by the `tN` index (the prototype uses 8192, the same order of magnitude as `VAL_MAX`
  of `backend.zcr`); a value that exceeds the capacity simply skips the optimization, **without an error** -- the optimizer must not turn
  a program that could be compiled into one that cannot.
- `sh tools/bootstrap.sh` does not add `--opt` for now; to test the optimization self-hosting use
  `ZINCAR_OPT=1` or a manual command. Change the build script when it becomes on by default.

---

## 5. Risks and trade-offs

### 5.1 golden / hash churn

> Historical planning note: generated golden snapshot files were later retired in favor of
> structural, behavioral and inline assertions; the text below records the original plan.

- Zero churn when off by default: the existing tests and the driver's three-generation
  hashes are all preserved. This is the most important item -- the optimization must not replace every historical baseline at once.
- The optimization path gets its own structural/inline checks and a recorded opt three-generation hash,
  separate from the default checks, so that "one optimization bug" is never silently written into a baseline.
- The three-generation hash proves only **determinism**, not that the optimization is correct (`ARCHITECTURE.md` Trust Anchor).
  Turning the optimization on necessarily changes the hash; the new hash is just a new baseline, not "cleaner".
  Correctness still rests on native execution against hand-computed expectations and an A/B against the old zincar1.

### 5.2 The "the frontend does not optimize" invariant

- Do not write the pass into `codegen.zcr`. Once the output of `cc_front` is no longer a literal translation of the source,
  the `--emit=ir` diffs, the structural expectations of `tests/codegen.zcr`, and the trust that
  "the frontend is only a translator" all break.
- `--emit=ir --opt` is the only entry point to inspect the optimization result; the IR it outputs is not a literal translation of the source,
  and this must be stated clearly in the documentation and in the test names.
- The current IR text parser has a boundary: `load[immediate + 0]`, `store[immediate + 0]`
  and `br immediate, L1, L2` are rejected (the syntax table allows them, but the implementation of `parse_inst` only accepts
  `tN/pN`). The optimizer must avoid these three shapes, otherwise the `print → parse` round-trip fails.
  The boundary itself should be recorded as a small spec correction, but the optimizer must not "fix" it.

### 5.3 The boundary of the IR oracle

- An IR pass has a structural oracle: optimized IR must round-trip through `compiler/irprint.zcr` and
  preserve expected native behavior; hand-computed expectations and native A/B checks remain necessary.
- The backend regalloc **has no** IR-level oracle. It can only rely on:
  - the old `zincar1` compiling the same input, A/B on stdout/exit code;
  - the full test suite (including 200 arguments, stack arguments, syscall);
  - hand-computed boundaries (register spills, callee-saved restoration, 16-byte alignment);
  - optionally keeping a `--no-regalloc` backend switch, so that "the two landings of the same IR"
    can be compared. The switch is for debugging only, not a language feature.
- Do not take the regalloc to be correct because "the three-generation hash converges"; that only proves determinism.

### 5.4 Non-SSA / aliasing

- The IR today allows repeated assignments (`t0` is rewritten in a loop), so **intra-block** propagation is safe
  and cheap; cross-block global CSE/LICM needs reach definitions or dominance relations. The first version should not touch them.
- If SSA is added later, keep it only as an internal representation of a pass and lower it back to `tN` at the end; do not write `phi` into
  the text IR (`ir/README.md` §6).
- The IR has no types and a pointer can point at any memory; without aliasing information a `load` cannot be lifted out of a loop
  and a `store` cannot be reordered. Register allocation only promotes scalars that are "already loaded into a temporary",
  and it leaves the memory accesses alone; promoting a struct field waits for the escape/aliasing information planned for the optional aliasing/escape pass.

### 5.5 Self-hosting and capacity

- A pass must work within `VAL_MAX` / the temporary limit / `IR_TEXT_MAX`; beyond that it gives up that
  rewrite instead of failing the compile. The "best effort" semantics of the optimizer is important: it must not narrow
  "the language subset that compiles".
- Inlining is the easiest to blow up the temporaries and the IR text; it must set an inlining budget (for example at most N
  instructions added per function, inlining only single-basic-block leaves) and skip when the budget is exceeded.
- With the optimization off by default, `seed/` is completely unaffected; the optimization only lives in the active `compiler/`.
  When it is turned on by default, a `seed/` rebaseline must be done first, otherwise the reset capability falls back to an older
  snapshot (this is a deliberate cost, not a bug).

### 5.6 Measurement noise

The prototype is consistently 6% faster on matrix, but bits is 3.3% slower. bits only deleted 14 instructions, so in theory
it should not be slower; the most likely cause is a change in the loop body alignment/layout. Conclusion: **a difference below 5% is not an
optimization gain**; accept with a median of 15 rounds, repeated twice, and looking at the IR/instruction count change as well. Do not introduce
a more complex pass just to smooth out a 1% fluctuation of some case.

---

## 6. Optional vs default: a recommendation

**Now (default-on edition)**:

- optimization is enabled by default; `--no-opt` selects the literal/unoptimized path;
- `--opt` remains accepted as a compatibility/idempotent flag;
- `--emit=ir`, the public CLI, the standalone native driver, `mkexe` and the JIT paths all share the same default;
- tests and bootstrap baselines pin the optimized default and use explicit `--no-opt` where they need the literal path;
- the bench report still records both optimized and unoptimized columns so gains are not confused with defaults.

---

## 7. The prototype and the measurement

`experiments/opt_proto/` (used only for this spike, not on the product path):

| File | Role |
|---|---|
| `opt.zcr` | the intra-block constant propagation + dead `Const`/`Copy` removal implemented in zincar; `include "../../compiler/ir.zcr"`; compiled with the current `zincar1` |

The historical timing/AB driver was retired with the old toolchain; the
prototype results below remain historical evidence.

Building/running `opt.zcr` (the current toolchain):

```sh
B=.build/bootstrap/macos-aarch64
$B/zincar1 experiments/opt_proto/opt.zcr --target=macos-aarch64 --stack=compiler > /tmp/opt.s
$B/zincar-as /tmp/opt.s --target=macos-aarch64 > /tmp/zincar-opt
chmod +x /tmp/zincar-opt
$B/zincar1 experiments/bench/matrix.zcr --emit=ir > /tmp/matrix.ir
/tmp/zincar-opt /tmp/matrix.ir > /tmp/matrix.opt.ir
```

Prototype results (median of 15 rounds, CPU user+sys, interleaved with the same batch of baselines):

| case | base ms | pass ms | Δ |
|---|---:|---:|---:|
| arith | 179.87 | 179.91 | +0.0% |
| bits | 54.54 | 56.33 | +3.3% |
| branch | 90.42 | 87.99 | −2.7% |
| calls | 46.53 | 46.32 | −0.4% |
| fib | 54.75 | 54.97 | +0.4% |
| list | 60.29 | 60.30 | +0.0% |
| matrix | 24.10 | 22.62 | **−6.1%** |
| strscan | 48.19 | 48.01 | −0.4% |

Other verification:

- The stdout/exit codes of all 8 cases match the unoptimized artifacts;
- All the optimized IR round-trips through `zincar-ir`;
- `examples/fib10.ir`, `sum10.ir`, `hello.ir`, `buf.ir`, `mem.ir`
  produced matching results before and after optimization;
- The IR line counts (prototype): arith 303→290, bits 341→327, branch 504→491,
  calls 357→344, fib 301→287, list 373→358, matrix 411→385,
  strscan 437→421. The drop mainly comes from the constant arguments and repeated constants; it is not the same as a proportional
  runtime gain (the backend already elides some adjacent store→reload).

The prototype once mistook `x & 1` for the identity `x`; the machine output immediately disagreed with the baseline.
This kind of error is exactly why hand-computed expectations and a machine A/B must exist together.

---

## 8. Open questions (to answer in the next round)

1. The final spelling of `--opt`: `--opt` (affecting asm and `--emit=ir`) or a separate
   `--emit=ir-opt`? This document is written with the former, for one fewer flag.
2. ~~Start register allocation from "intra-block stack-slot promotion", or go straight to linear scanning?~~
   **Decided**: go straight to linear scanning (leaf-function allocation first, then all functions).
3. ~~The inlining budget (the number of instructions added per function, the maximum function body size) must be measured from a real
   self-compilation input of `compiler/main.zcr`, not picked as a number.~~
   **Decided**: callee ≤24 instructions, ≤160 added per caller, ≤2048 for the whole module;
   also check `VAL_MAX` (8192) and `TMP_MAX`. The self-compilation of `compiler/main.zcr --opt` passes.
4. ~~Whether a `--no-regalloc` debug switch is needed, and in which test it is pinned down.~~
   **Decided**: `--no-regalloc` lives in `tests/regalloc.zcr`; inlining adds
   `--no-inline`, pinned down in `tests/inline.zcr`.
5. ~~When to turn it on by default?~~ **Decided:** optimization is now the default
   across compiler, CLI, native driver, `mkexe` and JIT paths; `--no-opt` preserves
   the literal/unoptimized path and `--opt` remains accepted for compatibility.
