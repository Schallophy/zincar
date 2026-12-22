# regalloc_proto — register allocation spike on non-SSA IR

> Status: feasibility prototype, **not on the product path**. It only reads `.ir` text, does not modify `compiler/`,
> `seed/` or the test suites, and does not emit an assemblable `.s`.
> Related decision doc: `spec/regalloc.md`.

This spike answers one question: zincar's IR is not SSA (`tN` can be defined repeatedly), so
does register allocation have to do SSA / reaching definitions first?

The answer: **no**. Under a "one storage location per tN" model (which is exactly the backend's current
`kfind` slot model), the allocator can do a linear scan in **name** units directly; the only
dataflow analysis it needs is liveness, not reaching definitions. On the three target hot loops the prototype takes
`ldur/stur` from 19 / 36 / 15 down to 0 / 0 / 1.

## Files

| file | purpose |
|---|---|
| `irparse.py` | read-only IR text parser: function → instruction → operands. No validation, no printing. |
| `regalloc.py` | CFG, liveness (iterate to a fixed point), natural loops, name linear scan; plus approach (a)'s per-def vreg + reaching definitions + union-find implementation, for comparison. |
| `estimate.py` | runs both allocations over the 8 cases, counts intervals/spills/peaks and estimates emission cost; with `--asm` it reads `ldur/stur` and instruction counts for the hot loops from the real `.s` for calibration. |
| `breakdown.py` | classifies hot-loop stack accesses by "is the value confined to a single basic block", answering "how much can in-block promotion get". |
| `emit_demo.py` | turns one function's allocation result into an "emission plan" table (illustrative, not assemblable). |
| `check.py` | analysis-layer self-check: CFG edges, uninitialized reads, name/vreg decision consistency, determinism. |
| `reproduce.zcr` | one-command rerun: bootstrap artifacts → 8 `.ir`/`.s` → two reports → `walk` emission plan. |

## Reproduce

```sh
PY=python3.12 ./tools/bootstrap.py
bin/zincar run experiments/regalloc_proto/reproduce.zcr --raw -- "$PATH"

# self-check (8 bench + the compiler's own IR, if you have already generated zincar.ir)
python3.12 experiments/regalloc_proto/check.py /tmp/regalloc-ir 8

# allocation/emission detail for a single function
python3.12 experiments/regalloc_proto/emit_demo.py /tmp/regalloc-ir/list.ir walk L1 \
    --regs 8 --pool caller
```

`reproduce.zcr` only writes `/tmp/regalloc-ir` and `/tmp/regalloc-asm` (overridable with argv[2] / argv[3]), and drops no artifacts into the repo.

## How to read the numbers

* The **real `.s`** column counts `ldur/stur` / all instructions by block label in the output of
  `zincar1 --target=macos-aarch64`; it agrees with the 19/36/15 in `experiments/bench/DISASM.md`.
* The **baseline model** is the slot model of "one load per operand, one store per result", and it **does not**
  simulate the current backend's x0 cache or "single use is not written back". So the model's baseline stack access count is 5%–25% higher than the real
  `.s`; this only affects the denominator of the "reduction", not the post-allocation approximation.
* **After allocation** is an estimate: operands/results homed in registers no longer touch the stack; spilled ones are still one
  load/store; an immediate is one mov; a compare/remainder is 1–2 ALU. It is the **opposite of a lower bound**:
  it assumes the new emitter can use home registers directly as ALU operands, which holds on arm64
  (`add/sub/mul/and/...` all accept any register).
* The leaf-function increment uses only caller-saved, with no prologue save cost; full-function allocation's
  callee-saved save/restore is counted separately at `2*ceil(k/2)` instructions per function and does not enter the hot loop.

## Summary of conclusions

1. **Redefinitions cluster at loop variables and short-circuit join points**: `walk` has only `t0`;
   `scan` has `t0/t1/t11/t13/t15`; `mul` has `t0/t3/t6/t7`. The definitions at those points
   *have to share storage anyway* (loop back edge / the same name read after a branch join), so splitting into
   per-def vregs does not shorten the live ranges.
2. **per-def vreg and name allocation produce exactly the same register/spill decisions on the 8 bench**;
   in the compiler's own 397 functions only 3 functions and 2–11 operands differ.
3. **In-block promotion is not enough**: 46%–78% of the stack accesses in the hot loops come from values that cross blocks / are loop-carried;
   and in-block promotion still needs an emitter where "a value is a register inside the block and stored back at block boundaries" —
   the emission cost is almost the same as whole-function allocation. So in-block is not worth doing first.
4. **The leaf-function increment** (no `call`/`syscall`, 8 caller-saved) already hits
   the three target functions `list`/`strscan`/`matrix`, and needs no change to the ABI, prologue, or assembler.
