# Repository map and maintainer workflow

The [quick start](quickstart.md) is the user entry point. This page answers
where a change belongs and what should stay reproducible.

| Role | Paths | How to treat them |
| --- | --- | --- |
| Live compiler and assembler | [`compiler/`](../compiler/), [`limits/`](../limits/) | Fix language, lowering and target behavior here, with spec and tests. |
| Live libraries and runtime | [`lib/`](../lib/), [`rt/`](../rt/) | Public APIs and implementation code. Check callers and platform contracts before changing either. |
| Toolchain entry points | [`bin/`](../bin/), [`tools/`](../tools/), [`ir/`](../ir/) | The user launcher selects tools; the verifier and interpreter also have live responsibilities. A file is not historical just because it is Python. |
| Frozen verification inputs | [`seed/`](../seed/), [`cc/`](../cc/), [`asm0/`](../asm0/), [`zincarc`](../zincarc), [`bootstrap/`](../bootstrap/), [`bootstrap.lock`](../bootstrap.lock) | The old Python compiler/assembler build the frozen seed. Pinned source snapshots connect that seed to the live compiler. Do not copy live language changes back to the seed or rewrite existing anchors. |
| Standalone historical exhibit | [`seed0/`](../seed0/) | The hand-written ELF hello demonstrates an earlier starting point. It is not a compiler bootstrap input, but its own demonstration and tests are intentional. |
| Tests and deterministic fixtures | [`tests/`](../tests/), [`tests/fixtures/`](../tests/fixtures/), [`tests/golden/`](../tests/golden/) | These encode observable behavior and regressions. A digest can be a reproducibility check; it is not a disposable build output. |
| Examples and experiments | [`examples/`](../examples/), [`experiments/`](../experiments/), [`bench/`](../bench/) | Check dependencies and reproduce before retiring anything. Some files double as native acceptance fixtures or performance baselines. |
| Optional C translation and vendored upstreams | [`translate/`](../translate/), [`vendor/`](../vendor/) | The converter uses pinned Clang LibTooling; the generated sources build with Zincar alone. See [translation](translation.md). |
| Generated outputs | `.build/`, `.cache/zincar-tests/`, adjacent `*.mkexe` stamps | Local artifacts and receipts, not source replacements or the toolchain provenance. Keep them out of tracked changes. |

## Verify a change

The source cycle verifies that the compiler can be rebuilt with **no saved
Zincar tools**. It uses the frozen Python entry, then follows
[`bootstrap.lock`](../bootstrap.lock) and rebuilds the live sources.
Generation convergence is evidence of reproducibility, not proof that
generated programs are correct. Keep semantic expectations, IR-interpreter
comparisons and target-native tests as independent evidence. See
[the bootstrap rules](../spec/bootstrap.md) and [CI phases](ci-phases.md).

From a checkout of the intended commit:

```sh
# Linux/macOS: clean source provenance, then the independent test suite.
python3 tools/bootstrap.py --cold
./bin/zincar test -j 4 --strict --trust
```

On Windows, run `python tools/bootstrap.py --cold` and
`python -I -B tests/windows_install.py`. Use `--install` if you want
checkout-local tools for ordinary work; `--cold` verifies but does not keep
the binaries. For comparisons, use two fresh checkouts or worktrees pinned
to exact commits. The [test guide](../tests/README.md) lists suite names and
local quick, cached and full testing options.

Ordinary caches and pinned input trees are different. A stale installed
tool pair can be rebuilt; the original seed and earlier anchors are what
make an independent rebuild possible. If a frozen predecessor cannot
compile the next version, design a bounded intermediate anchor rather
than editing history or giving the seed new application-language features.

## Inspect a large AST snapshot

Small or hand-authored cases keep readable expected output. Some large
compiler ASTs store only a lowercase SHA-256 plus a trailing LF in
[`tests/golden/parse/ast/`](../tests/golden/parse/ast/). Fixed examples and diagnostics retain exact baselines. Live compiler sources are
expanded and parsed on every run; the suites check output structure and compare
repeated large dumps of the same source rather than pinning a changing digest.
A failing AST dump stays in the test scratch directory.

To inspect the complete output on Linux/macOS:

```sh
work=$(mktemp -d)
./bin/zincar build compiler/flat.zcr --raw --stack=compiler -o "$work/zincar-flat"
./bin/zincar build compiler/astdump.zcr --raw --stack=compiler -o "$work/zincar-ast"
"$work/zincar-flat" compiler/main.zcr > "$work/main.flat.zcr"
"$work/zincar-ast" "$work/main.flat.zcr" --expanded > "$work/main.zcr.ast"
```

Use the base and candidate checkouts for a full diff. For an intentional change
to a fixed fixture, use `./bin/zincar test --update parse`. Frozen-source
provenance, binary fixtures and multi-generation convergence are separate.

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
