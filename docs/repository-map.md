# Repository map and maintainer workflow

The [quick start](quickstart.md) is the user entry point. This page answers
where a change belongs and what should stay reproducible.

| Role | Paths | How to treat them |
| --- | --- | --- |
| Live compiler and assembler | [`compiler/`](../compiler/), [`limits/`](../limits/) | Fix language, lowering and target behavior here, with spec and tests. |
| Live libraries and runtime | [`lib/`](../lib/), [`rt/`](../rt/) | Public APIs and implementation code. Check callers and platform contracts before changing either. |
| Toolchain entry points | [`bin/`](../bin/), [`tools/`](../tools/), [`ir/`](../ir/) | The user launcher selects tools; the verifier and interpreter also have live responsibilities. A file is not historical just because it is Python. |
| Native source bootstrap | [`bootstrap/native/`](../bootstrap/native/), [`tools/bootstrap.sh`](../tools/bootstrap.sh), [`tools/bootstrap.ps1`](../tools/bootstrap.ps1) | Shared source-only seed and production verification, with native platform-specific roots. |
| Frozen verification inputs | [`seed/`](../seed/), [`cc/`](../cc/), [`asm0/`](../asm0/), [`zincarc`](../zincarc), [`bootstrap/`](../bootstrap/), [`bootstrap.lock`](../bootstrap.lock) | The old Python compiler/assembler build the frozen seed. Pinned source snapshots connect that seed to the live compiler. Do not copy live language changes back to the seed or rewrite existing anchors. |
| Standalone historical exhibit | [`seed0/`](../seed0/) | The hand-written ELF hello demonstrates an earlier starting point. It is not a compiler bootstrap input, but its own demonstration and tests are intentional. |
| Tests and deterministic fixtures | [`tests/`](../tests/), [`tests/fixtures/`](../tests/fixtures/) | These encode observable behavior and regressions through structural, behavioral and inline assertions; generated golden snapshots are intentionally not maintained. |
| Examples and experiments | [`examples/`](../examples/), [`experiments/`](../experiments/), [`bench/`](../bench/) | Check dependencies and reproduce before retiring anything. Some files double as native acceptance fixtures or performance baselines. |
| Optional C translation and vendored upstreams | [`translate/`](../translate/), [`vendor/`](../vendor/) | The converter uses pinned Clang LibTooling; the generated sources build with Zincar alone. See [translation](translation.md). |
| Generated outputs | `.build/`, `.cache/zincar-tests/`, adjacent `*.mkexe` stamps | Local artifacts and receipts, not source replacements or the toolchain provenance. Keep them out of tracked changes. |

## Verify a change

The source cycle verifies that the compiler can be rebuilt with **no saved
Zincar tools**. The native source-only entry decodes a restricted seed from
the auditable native root and rebuilds the live compiler and assembler.
The legacy Python entry and [`bootstrap.lock`](../bootstrap.lock) remain
available for the installation migration.
Generation convergence is evidence of reproducibility, not proof that
generated programs are correct. Keep semantic expectations, IR-interpreter
comparisons and target-native tests as independent evidence. See
[the bootstrap rules](../spec/bootstrap.md) and [CI phases](ci-phases.md).

From a checkout of the intended commit:

```sh
# Linux/macOS: clean source provenance, then the independent test suite.
sh tools/bootstrap.sh --cold
./bin/zincar test -j 4 --strict --trust
```

On Windows, run `pwsh -File tools/bootstrap.ps1 -Cold` and
`python -I -B tests/windows_install.py`. Use the existing `tools/bootstrap.py --install` if you want
checkout-local tools for ordinary work; the native `--cold` verifies but does not keep
the binaries. For comparisons, use two fresh checkouts or worktrees pinned
to exact commits. The [test guide](../tests/README.md) lists suite names and
local quick, cached and full testing options.

On Linux x86-64 and either native macOS architecture, the transitional
checkout launcher can explicitly use the native source root to prepare its
development tools:

```sh
./bin/zincar --bootstrap=native rebootstrap
./bin/zincar --bootstrap=native build examples/fib.zcr -o /tmp/fib
./bin/zincar --bootstrap=native test math
```

These commands rebuild the current test, base and optimized tools from the
verified native pair, without preparing or using historical seed binaries
or production anchors. The checkout launcher itself still uses Python.
The explicit native mode forces a source rebuild per invocation. On a POSIX
checkout without the historical lock, ordinary builds and named live suites
select the native root automatically. Subsequent development invocations
check the exact source inventory and content digests and all six cached tools
and origin files before reuse; a mismatch triggers a fresh native build.
This local cache is not a cold-audit proof. With the historical lock present,
the legacy automatic, self and anchor routes are unchanged during migration.
The legacy build/seed/trust test suites remain separate until their
replacement paths have equivalent coverage. On a checkout without the
historical lock, the transitional source installer also builds the current
tools via the same native export before publishing its existing host layout.

Ordinary caches and pinned input trees are different. A stale installed
tool pair can be rebuilt; the auditable native roots, restricted seed sources and verified source
bridge make an independent rebuild possible. Keep the restricted
compiler small and regenerate its seed through the native audit when
needed. Do not add historical production anchors to the native route.

## Inspect a large AST dump

Small or hand-authored cases use structural checks and inline assertions.
Live compiler sources are expanded and parsed on every run; the suites validate
output structure and compare repeated dumps of the same source rather than
pinning a fixed output file. A failing AST dump stays in the test scratch
directory.

To inspect the complete output on Linux/macOS:

```sh
work=$(mktemp -d)
./bin/zincar build compiler/flat.zcr --raw --stack=compiler -o "$work/zincar-flat"
./bin/zincar build compiler/astdump.zcr --raw --stack=compiler -o "$work/zincar-ast"
"$work/zincar-flat" compiler/main.zcr > "$work/main.flat.zcr"
"$work/zincar-ast" "$work/main.flat.zcr" --expanded > "$work/main.zcr.ast"
```

Use the base and candidate checkouts for a full diff. Do not add whole-AST,
whole-IR or token snapshot files as regression fixtures; extend structural,
behavioral or inline checks instead. Frozen-source provenance, binary fixtures
and multi-generation convergence are separate.

## Notes from the entrance audit

Do not equate “no CI import” with unused. At the documentation audit
baseline `ba0cd80`, literal references to `tools/lexdiff.py` and
`tools/parsediff.py` in the active non-frozen tree were their own help,
the test guide and the translation map, not an automated runner invocation.
They are candidates for a future **manual-tool** review, not deletion
recommendations; confirm their reference path and external use first.

Conversely, `experiments/line-reader/jsonl-transform.zcr` still runs as
a framing fixture in [shared native acceptance](../tests/core_acceptance.py),
even though the [public filter example](../examples/jsonl-active.zcr) now
does real JSON transformation. Do not remove it based on its filename.
