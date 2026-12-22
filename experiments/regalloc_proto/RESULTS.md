# regalloc spike — data

> Reproduce: `bin/zincar run experiments/regalloc_proto/reproduce.zcr --raw -- "$PATH"` (artifacts in `/tmp/regalloc-{ir,asm}`).
> For the methodology and caveats see `README.md` and `spec/regalloc.md §7`.

## 1. Target functions: allocation units, intervals, spills

Real IR (`--emit=ir`, unoptimized):

| function | defs | distinct `tN` | redefinitions | blocks / join points |
|---|---:|---:|---|---|
| `walk` | 11 | 10 | `t0×2` | 6 / 2 |
| `scan` | 26 | 20 | `t0×2, t1×3, t11×2, t13×2, t15×2` | 20 / 7 |
| `mul` | 32 | 28 | `t0×2, t3×2, t6×2, t7×2` | 10 / 3 |

Interval = name (including `p0..pN`). 8 registers (the leaf-function increment pool):

| function | names | intervals | vregs | name spills | vreg spills | peak |
|---|---:|---:|---:|---:|---:|---:|
| `walk` | 10 | 12 | 12 | 0 | 0 | 4 |
| `scan` | 20 | 23 | 23 | 0 | 0 | 8 |
| `mul` | 28 | 31 | 31 | 1 | 1 | 8 |

10 registers (full-function allocation): all three functions are **0 spills** (`mul` peak 9).

## 2. Whole-function allocation (all functions, 8 registers, model estimate)

| case | IR instructions | names | vregs | spills (name/vreg) | peak | baseline stack accesses | after name | stack accesses removed |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| arith | 262 | 131 | 128 | 0 / 0 | 7 | 253 | 2 | 251 |
| bits | 294 | 148 | 145 | 0 / 0 | 7 | 288 | 2 | 286 |
| branch | 457 | 176 | 172 | 0 / 0 | 7 | 361 | 2 | 359 |
| calls | 302 | 163 | 157 | 0 / 0 | 7 | 295 | 4 | 291 |
| fib | 258 | 132 | 128 | 0 / 0 | 7 | 243 | 2 | 241 |
| list | 325 | 161 | 157 | 0 / 0 | 7 | 317 | 2 | 315 |
| matrix | 364 | 194 | 190 | 1 / 1 | 8 | 386 | 8 | 378 |
| strscan | 389 | 180 | 177 | 0 / 0 | 8 | 367 | 2 | 365 |

(The baseline model omits the current backend's x0 cache / single-use elision, so it is 5%–25% higher than the real `.s`;
"after name" is the emission cost estimate.)

## 3. First increment: optimize leaf functions only (8 caller-saved)

Real `.s` and the estimate:

| case | hot region | real .s instructions | real ldur/stur | estimated instructions | estimated stack accesses |
|---|---|---:|---:|---:|---:|
| arith | main:L1 | 34 | 13 | 34 | 13 |
| bits | main:L1 | 32 | 14 | 32 | 14 |
| branch | main:L1 | 31 | 11 | 31 | 11 |
| calls | main:L1 | 38 | 15 | 38 | 15 |
| fib | whole fib function | 26 | 8 | 26 | 8 |
| **list** | **walk:L1** | 50 | 19 | **21** | **0** |
| **matrix** | **mul:L7** | 39 | 15 | **25** | **1** |
| **strscan** | **scan:L1** | 113 | 36 | **69** | **0** |

For non-leaf functions "estimated" equals the real value (they do not enter the new path). The 0 added
`ldur/stur` in `walk` shows: all 19 stack accesses in the loop come from names homed in registers.

## 4. Ceiling of in-block promotion (`breakdown.py`)

| case | hot region | stack accesses (model) | within block | across blocks |
|---|---|---:|---:|---:|
| list | walk:L1 | 30 | 16 (53%) | 14 |
| strscan | scan:L1 | 58 | 30 (52%) | 28 |
| matrix | mul:L7 | 41 | 32 (78%) | 9 |

## 5. The compiler itself (`compiler/main.zcr --emit=ir`)

397 functions / 16167 IR instructions / 7781 values:

* 132 leaf functions, 1581 IR instructions; with 8 caller-saved, **0 spills**;
* all functions, 10 callee-saved: name mode has **22 spills** (397 functions,
  an average of 0.055 per function); the two modes together 44. Peak 10.

## 6. Analysis-layer self-check (`check.py`, 8 registers)

9 IR files (8 bench + `zincar.ir`), 568 functions, 9030 values:

* all CFG edges are legal;
* every use has a reaching definition (no uninitialized reads);
* repeated analysis on the same input gives identical decisions line by line (determinism);
* name vs per-def vreg reg/spill decisions: **0 differences** on the 8 bench,
  and in `zincar.ir` only 3 functions (`ir_lex`, `ld_norm`, `opt_func`) have 2–11
  operands that differ.
