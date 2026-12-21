# Verified frozen-anchor artifacts

A reusable artifact contains the latest **frozen** anchor's compiler and
assembler, the bounded token/AST predecessor compiler, the succeeding
token/AST compiler and assembler, and the pinned function-transition
compiler and assembler. The token/AST compiler is the predecessor for the
function-table witness. Later freezes advance only the current build's starting
pair, not either historical witness. The artifact is specific to Linux x86-64,
macOS arm64, Intel macOS, or Windows x64. It does
not cache or publish an installed kit, a PR compiler, a PR binary, or a JIT
runner. No executable belongs in Git.

## Produce on a trusted native host

Use a protected source checkout and a new directory outside it:

```sh
python3 -I -B tools/anchor_artifact.py produce /path/to/new-anchor-directory
```

This audits the source pins and rebuilds the frozen chain from the Python
seed in a disposable source-only tree. It never reads a checkout-local
`.build` and does not compile live PR tools into the artifact. The output is
a directory of seven named tools plus a canonical JSON manifest (format v3). The manifest
binds the host target, ordered anchor provenance and source digests (including
snapshot-local module manifests), the frozen seed and its build recipe, and
each executable's SHA-256 and name.

The printed manifest SHA-256 is a **candidate** for review and audit. Its
presence beside the binaries, or in a PR's comment, artifact, workflow output,
or metadata, is not by itself approval. The trusted workflow or release
orchestrator must control which manifest pins it supplies, outside any
PR-controlled setting. The main-branch CI producer records the digest after
an independent cold byte comparison; PR jobs derive and re-verify pins from
GitHub artifact metadata for the exact trusted main base run, as described
below.

## Verify and reconstruct current sources

Run the verifier from the trusted base and, if needed, point it at the PR's
separate source checkout. Supply the manifest digest from protected base
configuration, not from the downloaded directory:

```sh
python3 -I -B tools/anchor_artifact.py --source-root /path/to/pr-sources \
  verify /path/to/anchor-directory --manifest-sha256 "$TRUSTED_ANCHOR_MANIFEST"
```

The verifier does not unpack archives. It rejects unexpected filenames, unsafe
file types and links, wrong pin, wrong target or recipe, and altered bytes
before executing any artifact tool. Only checked bytes are copied into a
private stage. Current compiler and assembler sources are compiled there;
the fast check still builds and verifies subsequent **current** generations.
On POSIX it checks equality of three current compilers and their last two
assembly outputs; on Windows it runs the existing native self-build and tool
comparisons. The token, AST and function boundary witnesses run, as do capacity, stack,
frame and guard checks. POSIX public-CLI checks reuse a private newly reconstructed
current pair and still build the small source seed; fast verification fails
if those checks replay the historical anchors. Current tool SHA-256 receipts are printed, then scratch
outputs are discarded. This is not a replacement for installed-tool tests.

If the artifact directory is absent, the verifier runs the ordinary
source-only cold bootstrap. A present but invalid artifact fails closed,
rather than quietly falling back. A v2 artifact lacks the separate pinned
function-transition pair and is not interpreted as v3. Use a newly produced
and independently pinned v3 artifact, or run the existing source-only cold
command directly. Route other intentionally changed recipes to cold as well.
No verification step needs an artifact service or writes to a trusted cache.

Add `--compare-cold` to additionally run an independent full cold bootstrap
on exactly those source inputs and compare the actual resulting current
compiler and assembler byte-for-byte. This mode measures equivalence, not
the fast path alone.

## CI policy and integration boundary

`trusted-anchor.yml` produces a fresh predecessor artifact for every pushed
`main` revision (and manual main dispatch), not only for path-filtered
bootstrap edits. Its producer runs with the pinned action SHAs and the
upstream repository/main/push security checks, and `ci_anchor_producer.py`
runs a full independent source-only cold build plus byte-for-byte current-tool
comparison before the upload step. A cold or trust failure on a target stops
that job before publication, so main cannot advance a bad next predecessor.
The per-revision concurrency group keeps every pushed revision eligible, and
the artifacts keep the existing 90-day retention (about 1 MiB per target).
PRs and forks never have authority to publish.

Normal PR jobs use the trusted predecessor through an explicit provenance
chain rather than a mutable "latest" artifact:

1. The trusted-base routing job queries GitHub Actions metadata for a
   completed, successful push run on `main` with the exact PR base SHA as
   `head_sha`, validates repository id `1500105818`, workflow path, run id and
   attempt, and selects the per-target artifact by its exact name and run
   membership. The base is the first parent of the exact PR merge commit; if
   GitHub's event `base.sha` lags it, the router first verifies that parent is
   a main commit (`ahead`/`identical`, `behind_by == 0`, merge base equal to
   the parent) and checks out that trusted revision before routing. It
   downloads and digest-checks the archive, verifies its inventory/size, and
   emits the canonical manifest digest as a pin.
2. Each native job runs `tools/ci_intel_anchor_pin.py --fetch` from its own
   trusted-base worktree at that same verified base, re-verifies the run and
   artifact metadata against GitHub, checks the downloaded archive digest and
   pinned manifest, and stages the exact HEAD source recipe with the trusted
   verifier. Only a matching recipe proceeds; only then does
   `anchor_artifact.py verify-current` execute verified frozen bytes to
   rebuild the exact-HEAD current compiler and assembler and run convergence,
   token/function witnesses and policy gates.
3. POSIX jobs run the full strict functional suite and installed JIT/core
   acceptance against those exact-HEAD tools in bounded parallel lanes.
   Windows jobs use the existing Windows `verify-current` path and then the
   real installed CLI/publication/JIT/COFF/C ABI/core lanes; the fast path
   avoids repeating the source-only `bootstrap --install` rebuild. See
   [CI phases](ci-phases.md) for measured fast and cold timings.

If the exact-base artifact is unavailable, expired, not yet produced, offline
or has a recipe mismatch with the exact HEAD checkout, the native job prints a
visible cold fallback and runs the existing full source path. Provenance
contradictions, archive/digest/manifest tampering and unsafe archive
inventories fail closed rather than silently falling back.

Keep cold source reconstruction on main pushes, scheduled nightly runs, manual
`workflow_dispatch`, and PRs touching anchor, seed, bootstrap, bridge,
trust-recipe, policy-gate, CI/provenance sources (`tools/ci_*`, `tools/anchor*`,
`tests/ci_*`, `tests/anchor*`, and the native `ci.yml` and `trusted-anchor.yml`
workflows). Unrelated workflow files still run all four native checks through
the unclassified-path rule, but do not force the cold proof. Isolation of PR
builds and their tests remains required even when the anchor tools themselves
are trusted. No PR-generated artifact is ever accepted as a predecessor.

### Opt-in native pilot

Each existing native CI job (Linux x86-64, macOS arm64, Intel macOS, Windows x64) runs
the optional pilot on a PR only when the checked-out merge changes
`tools/anchor_artifact.py`, `tests/anchor_artifact.py` or
`tests/anchor_artifact_native.py` relative to its first parent. Those paths
are bootstrap-critical, so the job uses the cold proof. Set
`anchor_artifact_pilot: true` on a controlled manual workflow run (also cold)
to exercise all four native jobs explicitly. The default manual run and main
pushes do not run the pilot. No fourth check is added.

For a local native reproduction, use
`python -I -B tests/anchor_artifact_native.py windows-x86_64` or pass the
matching POSIX target. The same-worker manifest pin is for equivalence
testing only; the bundle is deleted, never published and never used as
installed or trusted CI input. The normal fast/cold checks stay intact. Logs
distinguish producer, fast verification, and independent cold comparison wall
times; none of these is a standalone installed-CI benchmark.

The AST reserve is measured on the immutable source that the bounded
predecessor actually compiles, not on live compiler sources. The native
transition test separately isolates the old AST ceiling: its fixture stays
below the old token and source ceilings, must be rejected with the old AST
diagnostic, and must compile and run under the verified dynamic anchor.
