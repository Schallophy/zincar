# seed/ — the frozen bootstrap snapshot

> **Python compiles only the source here, and never touches it again.**

## What this is

`seed/` is a **frozen, behavior-equivalent implementation snapshot** of `zincar/`. Its only purpose is to give
the compiler on the Python side (`cc/` + `asm0/`) **an input it can compile**.

It is **not required** to be byte-identical to `zincar/`: `zincar/` may use the new syntax, while `seed/` only needs to
**implement** the same semantics while staying inside the old subset Python can compile. The full rules are in
[`spec/bootstrap.md`](../spec/bootstrap.md).

The whole chain runs this way:

```
cc/ + asm0/  ──compile──▶  seed/   ──yields──▶  seed1 / seed-as
                                            │
                               seed1 ──compile──▶ zincar/  ──▶ zincar1 / zincar-as
                                            │
                              zincar1 ──compile──▶ zincar/  ──▶ zincar2  ← the hashes must converge
                                            │
                              zincar2 ──compile──▶ zincar/  ──▶ zincar3  ← zincar2 == zincar3
```

After cloning, run `bin/zincar`; the first step is Python compiling `seed/`. **Python's capability only needs to cover
the syntax `seed/` uses.** How `zincar/` evolves never requires Python to change along with it.

## Why not "keep maintaining the Python backend forever"

Without `seed/`, `cc/` would have to keep being able to compile the **latest syntax** of `zincar/` — every new
language feature would have to be implemented once more on the Python side. That is a permanent second compiler.

With `seed/`, `cc/` only needs to compile **this snapshot**. New syntax is understood by "the compiler produced by the
previous zincar" — the compiler pushes itself forward. Python's maintenance cost drops from "every new syntax"
to "zero".

`seed/` and `zincar/` drift further apart over time; that is the **design intent**, not neglect.

### Daily life after the freeze (2026-12)

- **Do not** change `cc/`/`asm0/` anymore just to make "both sides byte-identical". The Python side is responsible only
  for `seed/`.
- Language features, backend optimizations and assembler changes all go into `zincar/` only; bootstrap one generation with the current `zincar1`.
- Acceptance cannot look only at the three-generation hashes: run **`ir/interp.py`** and
  **the previous `zincar1`** on the same input as well, and stdout/exit codes must match; where byte-level regression matters, use golden
  expected output, not the Python reference implementation.
- When you suspect a bug in codegen/backend itself, go back to `seed/` (or the most recent rebaseline)
  to reset; do not just let the suspect `zincar1` compile itself and call it done.

**Rebaselined in 2026-12 to the version that includes arm64**: both `zincarc seed/main.zcr` and
`zincarc seed/as.zcr` compile with `macos-aarch64` as the target, and cold bootstrap no longer borrows Python
to compile the current `zincar/`. The current snapshot includes the arm64 backend's local optimizations (`ldur/stur` direct addressing,
single-use temporaries not written to the stack), the `[N]T` compile-time bounds check, the frontend implementations of `for` and generic `[]T`/range slices/
`ptr`, and the optional `--opt` (IR pass + arm64 whole-function register allocation,
disabled by default); the arm64 three-generation hash is `670eb727910c29ca…`. `zincar/lexer.zcr` already uses `for`,
`seed/lexer.zcr` keeps the equivalent `while` — the first incremental divergence point. On the Python side,
`cc/front/loader.py` and the `loader.zcr` here follow the same rule: strip comments during include expansion,
keep line numbers unchanged. The standard flow:

```sh
./tools/bootstrap.py              # Python -> seed1/seed-as -> zincar1/zincar2/zincar3
./tools/bootstrap.py --install    # also update the .build cache of bin/zincar
```

## Two disciplines

### 1. New syntax goes through the "syntax ladder"

`zincar/` cannot jump in one step to syntax the "previous generation of the compiler does not understand". The order for adding a new feature is:

1. Implement it in `zincar/` with the **old syntax**;
2. Bootstrap one generation (`seed1 → zincar1`), confirming the new compiler already knows it;
3. Only after that may you rewrite it in `zincar/` using the **new syntax**.

Skipping step 2 = `seed1` cannot compile `zincar/`, and the bootstrap chain breaks on the spot. No bootstrap language can avoid
this rule.

### 2. Rebaseline periodically

Every few versions, regenerate a `seed/` from the current `zincar/` (still ensuring the old `cc/` can compile it).

- When `zincar/` has not yet used the new syntax: `cp zincar/*.zcr seed/`.
- When it has already diverged: sync only the **implementation** into `seed/`, keeping the old spelling in `seed/`;
  do not `cp` over the divergence point, otherwise Python immediately cannot compile `seed/`.

This is **not** maintaining Python — Python does not need a single line changed; what is refreshed is the snapshot content.
The criterion for rebaselining is "can `cc/` still compile `seed/`", not "are `seed/` and `zincar/` the same".

### 3. Incremental divergence (curated seed)

`seed/` must **implement** the current language (otherwise seed1 cannot compile a `zincar/` that uses the new syntax),
but it **does not need to use** the new syntax: `for` can be written as `while` in seed, and `[]i64` can be
written in seed as a raw address + a hand-passed length.

So divergence happens step by step, per file and per construct: by default `seed/ == zincar/`; only when `zincar/` actually
starts using some new construct does that file keep the old spelling in `seed/`. The order of the syntax ladder is:

1. Implement the feature in `zincar/` with the old syntax;
2. Bootstrap one generation, confirming seed1 knows it;
3. Only then use the new syntax in `zincar/` (`seed/` keeps the equivalent old spelling);
4. Bootstrap again, confirming seed1 can compile a `zincar/` that uses the new syntax.

Besides the three-generation convergence, `tests/seed.zcr` also compiles the same batch of sources with `seed1` and `zincar1` and compares
the products — this is the **behavior drift** check between `seed` and `zincar`, not a comparison of the sources.

## The trust anchor is not lost

M6 says "the bootstrap chain does not produce trust, it only transmits trust, so there must be a section that is not on the chain".

That section is now `cc/` + `asm0/` + `seed/`: they do not go through bootstrap, and they are the only place in the whole chain that can say
"start from here". Deleting them, the system still runs, but you lose the **reset** capability — after contamination there is
nowhere to retreat.

After `seed/` is frozen, `cc/` retreats from "the other half that must be kept in sync" to "a snapshot for offline reset":
it does not participate in everyday iteration, and is only brought out to recompile when contamination is suspected.

## Cross-generation facts that have been verified

After the most recent rebaseline (2026-12, including arm64 whole-function register allocation), `seed/`
and `zincar/` are the same source, so this check holds trivially:

```
seed1 compiles zincar/main.zcr → 97c3a69f…   byte-identical to .build/zincar1 ✓
```

History has also verified a **genuinely cross-generation** case: when `seed/` used the source of `e08f2c9` (two commits earlier than then)
and `zincar/` used the source of that time, `seed1 compiles zincar/main.zcr → 6773ef13…`, byte-identical to
.build/zincar1. That is, the chain "previous-generation seed → current version" is open, not just "the same version
compiling itself". The next seed milestone should redo this kind of cross-generation check.

## Constraints

- **Must build at the repository root**: `$RT` resolves `rt/zcr.zcr` relative to the cwd (see `zincar/loader.zcr`).
  Compiling in a subdirectory reports `rt/zcr.zcr:1: error: cannot read file`.
- `seed/` and `zincar/` share `rt/zcr.zcr`. Changing the runtime affects both.
