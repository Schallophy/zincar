# The bootstrap language and the curated seed

> Status: **incremental divergence adopted, 2026-12**.
> This page defines the responsibility boundaries among `seed/`, `compiler/` and the Python side (`cc/` + `asm0/`),
> and the order that must be followed when adding a language feature. It is the governing rule above `seed/README.md` and `spec/json-language-features.md §4`;
> in a conflict, this page wins.

## 1. Two languages, not one

| | Compiler implementation language (bootstrap language) | User language (user language) |
|---|---|---|
| Who uses it | `compiler/*.zcr`, `seed/*.zcr` | `examples/`, `tests/`, `experiments/`, user programs |
| Who must understand it | **the Python side only understands the syntax of `seed/`** | the previous generation of the compiler (seed1 / zincar1) |
| Can it evolve | only add sugar that **Python already understands**, or go through the curated seed | anything goes, landed via the syntax ladder |

The key distinction is not "which syntax" but two actions:

- **implement** a feature: write its parsing and lowering in parser/codegen.
- **use** a feature: actually write `for (...)`, `[]i64`, `struct` in the source.

`seed/` must **implement** the current language (otherwise seed1 cannot compile a `compiler/` that uses the new syntax),
but `seed/` **does not need to use** the new syntax. It can keep writing the same logic with `while`, `*u8`.
That is the whole content of the curated seed: **equivalent behavior, the spelling may diverge.**

## 2. The chain

```
cc/ + asm0/ (Python)  ──compile──▶ seed/            ──▶ seed1 / seed-as
seed1 + seed-as        ──compile/assemble──▶ compiler/as.zcr   ──▶ zincar-as
seed1 + zincar-as      ──compile/assemble──▶ compiler/main.zcr ──▶ zincar1
zincar1 + zincar-as    ──compile/assemble──▶ compiler/         ──▶ zincar2
zincar2 + zincar-as    ──compile/assemble──▶ compiler/         ──▶ zincar3
```

With **bootstrap anchors** (2026-12), the first stage is an advancing frozen source snapshot:

```
seed1 + seed-as        ──compile/assemble──▶ bootstrap/<a1>/src  ──▶ anchor1
anchor1 + anchor1-as   ──compile/assemble──▶ bootstrap/<a2>/src  ──▶ anchor2
...
last anchor + its as   ──compile/assemble──▶ compiler/             ──▶ zincar1
```

`bin/zincar` builds this chain; `tests/bootstrap.zcr` verifies it. Anchors are frozen **source**
snapshots (`src/compiler` + `src/rt`; anchors cut before the rename keep `src/zincar`), never binaries. Snapshots that need standard sources include `src/lib/source.zcr` and
`src/lib/sha256.zcr`; snapshots whose compiler uses named local modules also include their required
`src/compiler/*.modules` manifests. The transition anchor `2026.12.21-8f2190f` freezes all `.zcr`
sources under `compiler/` and `rt/`, those two `lib/` sources, and `compiler/main.modules`,
`compiler/as.modules` and `compiler/jitc.modules`. Anchor builds pass module sources from the snapshot
itself (`--module-source=compiler/...` relative to `src`); older anchors without manifests are built
without module flags. Frozen snapshots that predate the import retirement keep their quoted `import`
sources and are compiled only by their predecessor anchor, never by the live compiler, whose loader
rejects that retired syntax. The first anchor is built by the Python seed; each
later one by the previous anchor. `bootstrap.lock` lists the chain; every anchor's
`PROVENANCE.md` records its source commit, language version and build recipe. Naming is
`bootstrap/YYYY.MM.DD-<shortsha>/`; anchors are immutable and only ever appended.

The assembler has to be produced before the compiler: the compiler's own `.cas` already has 8258 symbols, more than
the 8192 slots of seed-as; while the `.cas` of as.zcr has only about 2019 symbols, which seed-as can still
assemble. `ASM_SYMS` in `compiler/as.zcr` is therefore raised to 16384, and the seed does not need to follow.

Criteria (`tests/bootstrap.zcr` implements them):

1. `zincar2.s == zincar3.s` (byte-for-byte);
2. `sha256(zincar1) == sha256(zincar2) == sha256(zincar3)`;
3. `examples/fib.zcr` compiled by `zincar3` exits with code 55;
4. `examples/samples.zcr` compiled by `zincar3` exits with code 42, exercising
   a named bound, a typed array initializer, a signed 16-bit window and a 32-bit result field;
5. `examples/result.zcr` compiled by `zincar3` exits with code 42, exercising
   by-value payload enums, nested exhaustive matching and a slice argument.
   The Windows native test runs the same example with its final compiler.

Python ever only eats `seed/`. Whether `compiler/` uses the new syntax is none of Python's business.

### Advancing a bounded compiler

An anchor's executable has the limits baked into that anchor's source. Raising the
live compiler's own constants cannot help when the old anchor cannot compile it.
First cut a small intermediate source stage that fits the old budgets and emits
the enlarged compiler. Only then increase the size of the next compiler source.
The December 15 stage raises source/tokens/AST to 512 KiB / 163840 / 81920
respectively. Its starting measurement at fdf87b9 was 388422 bytes,
112901 lexer tokens and 62124 AST nodes. It does not grow unrelated limits or
change either earlier snapshot. The Python seed reads its own frozen constants.

The next stage, `2026.12.15-2cf07da`, avoids a separate bump allocator just to
format label names. The single caller interns/copies the resulting bytes into
the IR arena before its local format buffer goes out of scope. The previous
stage uses 65,408 of its 65,536 scratch bytes to build this new stage (8,176 of
8,192 generated names); its input and all earlier inputs stay frozen. The new
stage counts labels directly and allows 16,384. This is a lowering budget:
the assembler's independent symbol table holds function, data, backend-helper
and other symbols as well as generated labels. That historical table had 16,384
slots; the live assembler grows its table as needed. Compiling the current
compiler into native code continues to verify both resources in practice.

This is also the first frozen stage that understands `--stack=compiler`.
The chain tests for the option on the compiler at each handoff: older stages
use their historical large reserve and newer stages explicitly request the
same profile. The known Windows compatibility wrapper has fixed argument
arity; it uses the old reserve without being probed. The ordinary executable
reserve and Win64 compatibility transition are unchanged.

The live host drivers and POSIX kit builder get their compiler-tool profile
from `tools/tool_policy.py`. Only a native probe's usage exit (2) selects
the legacy fallback. The Windows handoff passes the wrapper state explicitly,
never by source or executable name. This staged helper is not part of the
installed Windows build path. The Zincar trust driver, native Windows suite
and image checks deliberately keep their own expectations.

On Windows, `windows_native_after` in the lock file names the last anchor
run through the historical ABI adapter. That anchor can emit Win64; later
anchors and the live compiler build directly as Win64. This keeps the checked
historical ABI conversion confined to the sources that require it.

### Source-only recovery check

Run `python3 tools/bootstrap.py --cold` with Python 3.9+ on a supported build host.

The cold check verifies the frozen first Zincar seed (`seed/*.zcr`) against
`tools/bootstrap_seed.json` and the ordered, byte-exact anchor inventory against
`tools/bootstrap_anchors.json` (including provenance and source paths). It checks
both the checkout and the staged bytes before compiling them. It
does not require Git metadata and rejects extra unlisted anchors, a reordered
chain, missing or added seed inputs, or altered frozen source bytes. Snapshot-local
`src/compiler/*.modules` manifests are permitted and digested with the sources; each must list
unique `compiler/<name>.zcr` files that exist inside the same snapshot, and malformed manifests or
unexpected locations are rejected. Older anchors keep their existing pins and digests unchanged.
These seed pins do not cover the historical `seed0/` demo or the Python driver. Git pins
frozen files to LF even when the host
uses `core.autocrlf=true`. The audit reads exact bytes; if an external copy
or editor rewrites line endings, restore those files from a fresh checkout.

Record an anchor only when the preceding compiler cannot safely support the
next required change. In the anchor PR include the limiting capacity or
incompatibility, proof that the preceding stage builds the new one, and the
cold timings on available hosts. After adding the stage and its provenance,
run `python3 tools/anchor_audit.py --append-new`. The command checks the
existing prefix and appends records for new stages only. Use
`--describe <new-anchor>` to inspect one proposed record before appending. This
inventory detects accidental drift, not a deliberate coordinated rewrite of
both the source and its pins. Keep seed pins immutable and anchor pins append-only in Git.

The default output shows the current phase and total elapsed time. Use
`--cold --verbose` for the full log. It reports staged source bytes, each frozen anchor's source
size, and actual elapsed times. POSIX timings for individual anchors are from
the public driver's empty-cache reconstruction; the independent trust
reconstruction is timed separately as a whole. Windows reports each native
or compatibility-built anchor. Timings are elapsed wall time, including the
child processes for each stage, not summed CPU time. New diagnostics go to
stderr and are not CI
time thresholds, and must not be used to skip an older stage.

Unlike a warm `rebootstrap` (which may reuse a cached seed or anchor), this starts in
a disposable directory containing only UTF-8 Python and Zincar sources, the launcher
scripts, anchor provenance and source inventory, and the lockfile. Neither `.build/`, `.cache/` nor `seed0/hello` is copied.
Use the desired Python interpreter to invoke the command: it deliberately ignores
`PY`, `BOOTSTRAP_DIR` and the calling shell's tool lookup path for the nested builds.

1. `bin/zincar rebootstrap` reconstructs the seed, anchors, optimized release tools
   and unoptimized test tools. The release tools compile the self-hosted verification driver.
2. That driver (`tests/bootstrap.zcr`) starts again at the frozen Python seed and
   walks the source snapshots. It checks convergence and runs the example programs.
3. The wrapper compares the actual bytes of both seed pairs, both unoptimized tool
   pairs, all three compiler generations and the last two assembly outputs. No
   precomputed compiler hash or retained binary is an input to this check.

Historical boundary tests use the already-built frozen anchors in separate
scratch directories and can overlap the independent rebuild. After the byte
comparisons, up to two regression gates run at a time.

The command tests the **working sources**, including local edits. CI runs it on a
checkout to catch missing source files. It is a recovery test, not a sandbox or a
proof that the compiler is correct. Keep the full test suite and its `--trust` gate.

## 3. Incremental divergence

`seed/` is no longer required to be byte-identical after `cp zincar seed`. Divergence happens step by step, per file and per construct:

- **Default**: `seed/` is identical to `compiler/` (no divergence, cost 0).
- **Only when `compiler/` really does use some new construct** does that file keep the
  old spelling in `seed/`; the other files stay identical.
- The criterion for divergence is "can Python compile `seed/`", not "are the two sides identical".

So the everyday flow becomes:

1. implement the new feature in `compiler/` with the **anchor-era syntax** (parser/codegen/backend);
2. run `bin/zincar test`: the anchor chain builds the current source and the three generations converge;
3. **cut an anchor**: copy `compiler/` + `rt/` to `bootstrap/YYYY.MM.DD-<shortsha>/src`, append it to
   `bootstrap.lock`, write `PROVENANCE.md`, and verify the chain again;
4. the next source may **use** the feature; it is compiled by the new anchor;
5. repeat. `seed/` stays frozen and only needs to compile the first anchor.

The one-generation lag is inherent: a compiler cannot compile source that uses a feature it does not
implement, so the feature is implemented, frozen as an anchor, and only then used. `seed/` is the root;
anchors advance the floor.

## 4. Which features suit divergence

| Feature | Does seed need to implement it | Does seed also need to use it | Divergence cost |
|---|---|---|---|
| Pure sugar (`for`, `switch`, `else if`) | yes | **no** (seed uses `while`/`if`) | low, mechanical |
| Semantic features (`[]i64`, `struct`, range slices) | yes | **no** (seed uses old types/raw offsets) | low, as long as zincar does not use them |
| zincar itself starts using semantic features | yes | yes (or seed hand-writes equivalent old code) | **high**, long-term maintenance |
| Behavior fixes (parser/codegen logic) | yes | — | must be synced, or seed1 miscompiles zincar |

Conclusion: **sugar and semantic features are free to implement; using them in the compiler costs one anchor
generation** (implement, freeze, then use). The seed never has to follow the new spelling. Whether to cut an
anchor is decided by "how much coding cost it saves", not by default.

## 5. Drift comparison (drift check)

Three-generation convergence only proves zincar is self-consistent, not that `seed` and `zincar` behave the same.
`tests/seed.sh` therefore does one extra **behavior comparison**:

- `seed1` and `zincar1` each compile the same batch of sources (examples + one temporary program that deliberately
  uses the new syntax), and compare the `.cas` assembly text;
- only the **products** are compared, not the two compilers' sources;
- a mismatch = seed and zincar have already drifted in behavior; fix the seed first, do not keep adding features.

This check holds even when `seed == zincar` (the products are of course identical), so it can stay forever.

## 6. Trust anchor

- **Trusted**: `cc/` + `asm0/` (Python), `seed/`, and the frozen anchor chain under `bootstrap/`.
- **Verified**: `zincar1` and its descendants, via tests, three-generation convergence, anchor builds.
- The seed's duty is narrow: **compile the first anchor (and `seed/` itself) correctly**; it need not be correct for
  arbitrary programs.

The trust anchor is still "Python + frozen source snapshots"; anchors are source, not binaries. Each anchor's
`PROVENANCE.md` pins the commit it came from, so the chain is auditable from the root.

### 6.1 Historical macOS arm64 packaging bridge

The Python writer, seed-as and both 2026.12.14 assemblers originally emitted a zeroed
`LC_DYLD_CHAINED_FIXUPS`. macOS 15 rejects the first executable before entry
(`dyld: unknown imports format`), so a new anchor alone cannot repair that host.
The exception is confined to **image metadata**, not language or instruction generation:

* The cold Python Mach-O writer emits a valid empty fixup table. The live assembler
  independently implements the same layout (see [platform §4.6](platform.md#46-macos-aarch64)).
* For arm64 hosts only, `asm0/arm64_bridge.py` prepares local copies of `as.zcr`
  and `as_arm64.zcr` for the seed and the two named old anchors. It checks each old
  ARM writer's source digest before changing its metadata fields. The compiler, runtime,
  original snapshots, source-language ladder and anchor order stay unchanged. New anchors
  pass through unchanged. No current compiler source goes into the bridge.
* Each stage signs its own output as usual. No binary patcher, external linker,
  precompiled tool or copied executable participates. Inspect a stage directly with
  `python3 asm0/arm64_bridge.py seed/as.zcr .build/arm64-bridge` and diff the
  resulting sibling `as_arm64.zcr` against the frozen one. The pre-fix writer and
  its original recipe remain available at commit `569d920`.

The frozen seed and anchors predate the stack option and emit their large startup
reserve unchanged. The first live pair is built with those historical tools; the
successive live generations (including the release compiler and test toolchain)
explicitly request `--stack=compiler` so their recursion budget does not depend on the
ordinary app default. The cold gate checks emitted native reserves, an ordinary program,
and a 40 MiB frame with an explicit override.

From a clean checkout, run `./bin/zincar rebootstrap`, then `python3 tools/bootstrap.py`
and `./bin/zincar test -j 2 --trust --strict`. The standalone bootstrap reconstructs
the entire chain into its own directory rather than trusting the release cache.

## 7. Advancing the anchor

When the compiler source needs a feature it implements, cut a new anchor instead of touching `seed/`:

1. `bin/zincar test --trust` is green with the feature implemented but not used by the compiler source;
2. copy the frozen source inventory to `bootstrap/YYYY.MM.DD-<shortsha>/src`: `compiler/` and `rt/`
   `.zcr` sources, `lib/source.zcr` and `lib/sha256.zcr` when included by the snapshot, and the
   required `compiler/*.modules` manifests when the compiler uses named local modules (the snapshot
   keeps `src/compiler`; older anchors still have `src/zincar`, and `bin/zincar` / `tests/bootstrap.zcr`
   detect the layout per snapshot instead of rewriting the immutable ones);
3. append the name to `bootstrap.lock`'s `chain` and write `PROVENANCE.md` (source commit, language vN, recipe);
4. run `bin/zincar test` again: the new anchor is built by the previous one and compiles the current source;
5. only now may the source use the feature.

The criterion for an anchor is "the previous anchor can build it", not "seed/ can compile it". `seed/` is never
rebaselined; it stays the frozen root. Anchors are append-only; a mistake is fixed by cutting a new one.

### 7.1 The build driver's own ladder

`bin/zincar` rebuilds a stale **release** tool with the previous cached generation (Tₙ → Tₙ₊₁);
the anchor chain is only the cold-start floor and the verified path (`--bootstrap=anchor`, or
`zincar rebootstrap`). The **test toolchain** is always anchor-built: the suites' goldens are
calibrated against it, and it must not drift with the incremental release builds.
Each tool records its `origin` (self or anchor) in the cache, so the `--cached` stamp notices a change of
bootstrap even when the sources did not change. The independent evidence is `bin/zincar test --trust`,
which runs the seed/anchor bootstrap chain (seed → anchors → three generations); CI uses it, a local full run skips it (an
explicit `test seed` still runs it).

## 8. Explicitly not done

- Do not change the Python side just to make "both sides byte-identical".
- Do not jump, inside `compiler/`, to syntax the **latest anchor** does not understand. `seed1` only needs to build
the first anchor; it no longer compiles the current source directly.
- Do not commit a binary seed.
- Do not introduce a per-file edition mechanism (before there are external users it only adds compatibility-layer cost;
  language evolution is recorded in history by the spec's edition numbers).

### Capacity telemetry

The staged compiler command `zincar1 FILE --capacity-usage` writes eight fields (source bytes, lexer tokens, AST nodes, generated IR
labels: used and runtime limit for each). Fields 2, 4, 6 and 8 are `-` where
there is no standalone count or byte ceiling. Generated labels are still
bounded by the shared checked IR arena and the backend’s independent resources.
The cold bootstrap must still build the live compiler within its frozen
predecessor’s label budget; the live compiler is tested above the former 20,480
label cap. Live compiler source bytes and lexer-token/AST counts are dynamic
and are reported for diagnostics, not gated against a fixed source envelope.
Historical token and AST transition headroom is verified against the frozen
snapshots by `tests/bootstrap_token_anchor.py`. `zincar1 FILE --ir-arena-usage`
instead writes a `zincar-ir-capacity-v1` header and one
`lowering_arena_bytes USED LIMIT` row. It ends before optimization and
machine emission. The allocator's eight-byte-aligned cursor only advances
in this phase, so the row includes alignment padding and is the actual
lowering high-water mark, not an estimate or a measurement of later passes.

The staged assembler command `zincar-as FILE.cas --target=TARGET
--capacity-report` performs all regular assembly passes without emitting
the executable. After successful assembly its output starts with
`zincar-assembler-capacity-v1`, followed by `NAME USED LIMIT` rows.
Sizes are bytes; occupied symbol slots and PE import/reference rows are
counts. `symbol_slots USED -` counts distinct occupied definitions,
independently of the generated IR label count; it does not advertise a
default symbol ceiling. `symbol_bucket_bytes USED -` gives the final
requested bucket bytes. `symbol_peak_bucket_bytes USED LIMIT` gives the
largest simultaneous request, including old and new tables during resize.
Only this last row shows a numeric ceiling, and only when supplied as
`--symbol-memory-budget=BYTES`; otherwise its limit is also `-`. These are
requested table bytes, not page-rounded allocations, total assembler buffers,
or process RSS. On x86 targets the text/data/read-only sizes use a shared image buffer, so the
individual limits are reported as `-`; the shared image limit is shown
separately. AArch64 reports its separate scratch buffers. Total image
size includes headers and final format padding. PE rows cover import
directives, import-address slots, absolute-reference records and DLL groups;
temporary descriptor or relocation construction space is not measured.
A failed assembly emits neither a capacity report nor an executable image.
To preserve a previous output, stage the new output and replace it only on
success. Direct shell redirection with `>` can truncate the destination
before the assembler starts.


### Introducing checked generic functions

The generic-function implementation uses only the pre-feature language in
`compiler/`; the test sources are the first users of `fn name<T>(...)`.
The anchor chain therefore continues to rebuild the current compiler from
the original frozen source seed. Before using generic syntax in the compiler
itself, add a new immutable source anchor capable of building that syntax,
without editing any earlier anchor or adding a binary.

### Live AST storage

The live parser maps 16 KiB chunks of 256 records as needed. The current
98,304-node policy bounds the pinned-record budget to 384 maps (6 MiB);
the directory uses 3,072 bytes, and the struct table is separate. No live
node moves. Array bounds use program-local node ordinals, not an address
or a distance over a single fixed allocation. Both native compilation and
standalone AST dumping release the chunks after their last AST consumer.
The compiler-only recursion profile remains 4 KiB per possible AST level
(384 MiB virtual); the ordinary 32 MiB profile, historical PE fallback and
source, token and IR limits do not change. Frozen inputs and capacity-report
fields are unchanged.


When bootstrapping the live generation, the previous tool receives the live
generation's compiler reserve explicitly, computed from `compiler/limits.zcr`.
An anchor compiled as an anchor still uses its historical producer policy.
This prevents the same live sources from getting different first- and
later-generation image headers when the compiler profile evolves.
