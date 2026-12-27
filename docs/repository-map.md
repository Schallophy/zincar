# Repository map and maintainer workflow

The [quick start](quickstart.md) is the user entry point. This page answers
where a change belongs and what should stay reproducible.

| Role | Paths | How to treat them |
| --- | --- | --- |
| Live compiler and assembler | [`compiler/`](../compiler/), [`limits/`](../limits/) | Fix language, lowering and target behavior here, with spec and tests. |
| Live libraries and runtime | [`lib/`](../lib/), [`rt/`](../rt/) | Public APIs and implementation code. Check callers and platform contracts before changing either. |
| Toolchain entry points | [`bin/`](../bin/), [`tools/`](../tools/) | The user launcher selects native tools and source-built helpers. `bin/zincar` is a POSIX shell entry using the installed native driver fast paths or native source tool helpers (`tools/checkout-tools.sh`, `tools/native-driver-status.sh`, `tools/tool-policy.sh`) for build/check/run/emit/stack-report/rebootstrap, LLVM build/run, `test` (including cached/strict partitions) and project manifests. |
| Native source bootstrap | [`bootstrap/native/`](../bootstrap/native/), [`tools/bootstrap.sh`](../tools/bootstrap.sh), [`tools/bootstrap.ps1`](../tools/bootstrap.ps1), [`tools/install-posix.sh`](../tools/install-posix.sh) | Native source verification and checkout installation without any Python dependency. |
| Frozen seed | [`seed/`](../seed/) | The frozen Zincar source snapshot used by independent histories and restricted seeds; no Python compiler/assembler remains in the tree. |
| Standalone historical exhibit | [`seed0/`](../seed0/) | The hand-written ELF hello demonstrates an earlier starting point. It is not a compiler bootstrap input, but its own demonstration and tests are intentional. |
| Tests and deterministic fixtures | [`tests/`](../tests/), [`tests/fixtures/`](../tests/fixtures/) | These encode observable behavior and regressions through structural, behavioral and inline assertions; generated golden snapshots are intentionally not maintained. |
| Examples and experiments | [`examples/`](../examples/), [`experiments/`](../experiments/), [`bench/`](../bench/) | Check dependencies and reproduce before retiring anything. Some files double as native acceptance fixtures or performance baselines. |
| Optional C translation and vendored upstreams | [`translate/`](../translate/), [`vendor/`](../vendor/) | The converter uses pinned Clang LibTooling; the generated sources build with Zincar alone. See [translation](translation.md). |
| Generated outputs | `.build/`, `.cache/zincar-tests/`, adjacent `*.mkexe` stamps | Local artifacts and receipts, not source replacements or the toolchain provenance. Keep them out of tracked changes. |

## Verify a change

The source cycle verifies that the compiler can be rebuilt with **no saved
Zincar tools**. The native source-only entry decodes a restricted seed from
the auditable native root and rebuilds the live compiler and assembler.
The native source installer wrapper and POSIX shell checkout launcher use the native root.
There is no historical production lock or chain in the current checkout.
Generation convergence is evidence of reproducibility, not proof that
generated programs are correct. Keep semantic expectations, IR-interpreter
comparisons and target-native tests as independent evidence. See the [bootstrap rules](../spec/bootstrap.md) and the [test guide](../tests/README.md).

From a checkout of the intended commit:

```sh
# Linux/macOS: native entry for clean source provenance, then the independent test suite.
sh tools/bootstrap.sh --cold
./bin/zincar test --trust
```

On Windows x64, use the same native entry for source-only verification and
checkout installation, then run the installed CLI acceptance suite:

```powershell
pwsh -NoProfile -File tools/bootstrap.ps1 -Cold
pwsh -NoProfile -File tools/bootstrap.ps1 -Install
pwsh -NoProfile -File tests/windows-installed-acceptance.ps1
```

The installed suite requires Clang and the Windows SDK, exercises native and
LLVM backends, validates C ABI results and module resolution, and verifies
installation recovery in a disposable checkout. The [test guide](../tests/README.md)
lists suite names and local quick, cached and full testing options.

### CI checks

The `Linux x86-64` aggregate check requires every job selected by the CI
scope classifier. Explicitly allowlisted documentation, example and high-level
test changes run the Linux daily lanes; unknown paths, compiler, runtime,
bootstrap, ABI or workflow changes, scheduled runs and manual runs require all
four native platforms. A skipped lane is not a platform acceptance result.

Daily lanes share tools built from the exact current revision within the same
run, require all selected suite entries exactly once, and retain independent
cold source, trust and source-package verification. The classifier is read
from the event's base revision; incompatible event history falls back to the
full route. See the [CI workflow](../.github/workflows/ci.yml).

On Linux x86-64 and either native macOS architecture, the POSIX shell
checkout launcher can explicitly use the native source root to prepare its
development tools:

```sh
./bin/zincar --bootstrap=native rebootstrap
./bin/zincar --bootstrap=native build examples/fib.zcr -o /tmp/fib
./bin/zincar --bootstrap=native test math
```

These commands rebuild the current test, base and optimized tools from the
verified native pair, without preparing or using historical seed binaries
or production anchors. The launcher itself is POSIX shell; source-JIT execution is
native on Linux x86-64/AArch64 and both macOS architectures, with installed
manifests validated by `tools/jit-status.sh`.
The explicit native mode forces a source rebuild per invocation. On a POSIX
checkout ordinary builds and named live suites select the native root automatically. Subsequent development invocations
check the exact source inventory and content digests and all six cached tools
and origin files before reuse; a mismatch triggers a fresh native build.
This local cache is not a cold-audit proof. The build and trust suites use
the native root and retain their independent reference tests. The source
installer builds the current tools via the same native export before
publishing its existing host layout.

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
