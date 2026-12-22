# Test migration list (after the freeze)

After freezing the Python side in 2026-12, the "Python vs zincar byte-identical" assertions in `tests/` no
longer represent the current contract. This file marks each script's **referee type**, so the next round of optimisation
does not mix "historical comparison" with "current acceptance".

> Historical note: the generated golden snapshot directories described below were later retired; current suites use structural, behavioral and inline assertions instead. The table records the migration history.

Classification:

| Marker | Meaning | What happens after the freeze |
|---|---|---|
| `SEED` | only checks that Python can build `seed/`, or treats the frozen `ir/interp.py` as the semantic oracle | keep |
| `SEM` | hand-calculated expected values / interpreter vs machine code / structure checks | keep, but machine-code paths switch to the zincar toolchain |
| `TOOL` | uses `./zincarc` (the current Python implementation) as the compiler | move to the `zincar1` / seed chain; this is not an assertion type but a **toolchain migration** |
| `DUAL` | Python and zincar implementations byte-identical | migrate: structural/behavioral assertions / old-compiler A/B |
| `MIXED` | one script contains both DUAL and SEED/SEM/TOOL | split, migrate only the DUAL part |
| `GOLDEN` | post-freeze expected output / hashes (historical; now structural/behavioral/inline assertions) | retired snapshot files; checks remain inline |

## List

| Script | Current referee | Type | Migration action |
|---|---|---|---|
| `ir.zcr` | `ir/printer.py` round trip + `ir/interp.py` semantics | `SEED` / `SEM` | keep; the interpreter stays as the frozen semantic oracle |
| `backend.zcr` | interpreter vs zincar-be/zincar-as machine code; LLVM all 13 IR ops (optional clang) | `SEM` | migrated; machine-code path all zincar; the LLVM section skips without clang / on non-arm64 |
| `rt.zcr` | interpreter vs zincar1/zincar-be/zincar-as | `SEM` | migrated; machine-code path all zincar |
| `semantics.zcr` | hand-calculated constants + zincar1/zincar-as + interpreter | `SEM` | migrated; hand-calculated assertions kept |
| `build.zcr` | `bin/zincar` wrapper vs two-stage build, caching | `SEM` | migrated; the wrapper is Python and goes through the seed chain |
| `seed.zcr` | `cc/` can build `seed/` + `seed1` can build `compiler/` | `SEED` | migrated; this is the freeze boundary itself |
| `stdlib.zcr` | rt/lib layering | `SEM` | migrated; the layering invariants and the 256 KiB short-write check are kept |
| `front.zcr` | hand-written IR golden + interpreter + golden diagnostics | `GOLDEN` | migrated; machine-code path uses zincar1/zincar-as; runs in up to four shards |
| `lex.zcr` | golden tokens / golden diagnostics | `GOLDEN` | migrated; random differential disabled |
| `parse.zcr` | golden AST / golden diagnostics | `GOLDEN` | migrated; switched to zincar-flat expansion |
| `codegen.zcr` | golden IR / golden diagnostics | `GOLDEN` | migrated; zincar-ir round trip |
| `asm.zcr` | structural assembly checks + interpreter/machine code | `GOLDEN` | migrated; no longer compared byte-for-byte with the Python backend |
| `loader.zcr` | golden expansion / golden diagnostics | `GOLDEN` | migrated |
| `driver.zcr` | golden asm/IR/diagnostics + three-generation hash | `GOLDEN` | migrated; bootstrap and line numbers kept |
| `zincaras.zcr` | golden ELF / diagnostics + execution | `GOLDEN` | migrated; no longer compared byte-for-byte with `asm0` |
| `macho.zcr` | golden Mach-O hashes + lief structure + golden diagnostics | `GOLDEN` | migrated; structure checks kept |
| `target.zcr` | golden target assembly + golden diagnostics + IR independence | `GOLDEN` | migrated; arm64 behaviour checks kept |
| `selfhost.zcr` | golden IR / golden normalisation / zincar-ir round trip | `GOLDEN` | migrated |
| `arm64.zcr` | `zincar-as` vs `asm0/arm64asm.py`; bootstrap | `MIXED` | bootstrap/execution kept; Python assembler comparison becomes structural assertions or old-`zincar-as` A/B |
| `syscalls.zcr` | golden five names/sixth diagnostic + spec/zincar tables | `GOLDEN` | migrated; the Python table is kept as a `SEED` consistency check |
| `capacity.zcr` | zincar1/zincar-ast guardrails + Python reference accounting | `SEM` | migrated; the Python reference is kept as `SEED` |
| `regalloc.zcr` | a temporary probe runs `regalloc.zcr`'s allocation results + leaf-function emission/`--no-regalloc` | `SEM` | migrated; the probe is a suite-local fixture, `--opt` plugged into arm64 leaf-function emission |
| `safe.zcr` | `--safe` rejects raw operations / unsafe contexts; safe and raw artifacts agree | `SEM` | migrated; the safety boundary is opt-in, raw is unchanged by default |
| `runmacho.zcr` | direct exec vs mmap+jump rc / stdout / stderr byte-identical | `SEM` | Darwin/arm64 + clang only, loader off by default |
| `inline.zcr` | leaf calls vanish under --opt and stay under --no-inline; recursive/looping functions are not inlined | `SEM` | switch and behaviour contract for inlining |
| `licm.zcr` | --opt hoists loop-invariant Binops to the preheader; --no-licm keeps them | `SEM` | switch and behaviour contract for loop-invariant code motion (LICM) |
| `ind.zcr` | --opt hoists `a[i]`'s address chain to the preheader and emits `p += 8` at the loop tail; --no-ind keeps them | `SEM` | switch and behaviour contract for address induction |
| `global.zcr` | top-level `var` reads/writes/across functions/static initial values; the writable section is split only with globals, checked on x86/ELF too | `SEM` | globals + writable data section; without globals the old layout is byte-identical |
| `dce.zcr` | reachability from main along Call; --opt removes unreachable functions, --no-dce keeps them | `SEM` | function-level dead code elimination; callees left after inlining are removed too |

| `bootstrap_native_entry.sh` | isolated source-only native bootstrap, verified manifests and executed sample | `SEM` | keep; dedicated four-host bootstrap audit (Windows companion: `bootstrap_native_entry.ps1`) |

## Where the new referees live

### Structural, behavioral and inline assertions

The former generated snapshot directory was retired. Suites assert token/AST/IR
structure, deterministic output, execution behavior, round-trips and normalized
diagnostics inline in the test programs. Do not add whole-source token, AST, IR,
assembly or binary hash snapshots as regression files.

### Old-compiler A/B

- keep the previous generation `.build/zincar1.prev` / `zincar-as.prev` (copied before a cold start).
- run old/new compilers on the same input and compare **results** (stdout/exit code), not bytes.
- byte regressions are covered by structural and inline assertions; behaviour regressions are the old compiler's + interpreter's job.

## Suggested migration order

1. ~~`asm.sh`~~: migrated to structural assembly checks + interpreter/machine-code comparison.
2. ~~`zincaras.sh` / `macho.sh`~~: migrated to structural checks; no stored binary hashes.
3. ~~`target.sh` / `driver.sh`~~: migrated to structural target/IR/diagnostics checks; three-generation hash and line numbers kept.
4. ~~`lex.sh` / `parse.sh` / `codegen.sh` / `loader.sh` / `front.sh` / `selfhost.sh`~~: migrated to structural and inline assertions.
5. ~~`syscalls.sh` / `capacity.sh`~~: migrated; the Python reference is kept as `SEED`.
6. ~~`backend.sh` / `rt.sh` / `semantics.sh`~~: migrated to the zincar machine-code path.

## Principles

- **Do not change Python back**: when a test goes red, first decide whether it is a `DUAL` historical assertion, the `TOOL` old toolchain, or current behaviour.
- **Structural assertions are not a get-out-of-jail card**: they only guard against regressions, not "wrong from the start"; hand calculation/interpreter semantic comparison still runs.
- **Three-generation hashes only prove determinism**: they cannot replace hand calculation, the interpreter or the old compiler.
