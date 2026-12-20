# Verified frozen-anchor artifacts (local prototype)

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
binds the host target, ordered anchor provenance and source digests, the
frozen seed and its build recipe, and each executable's SHA-256 and name.

The printed manifest SHA-256 is a **candidate** for review and independent
pinning. Its presence beside the binaries, or in a PR's comment, artifact,
workflow output, or metadata, is not approval. The trusted workflow or
release orchestrator must control which manifest pins it supplies, outside
any PR-controlled setting. This prototype sets up neither pin distribution
nor cache publication.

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

Keep cold source reconstruction for changes to anchor, seed, bootstrap,
bridge, trust-recipe and relevant tool-policy sources, plus releases and a
periodic recovery run. Keep the independent cold comparison as the evidence
for each approved artifact pin. Never allow PR jobs to publish into the
trusted artifact namespace. Isolation of PR builds and their tests remains
required even when the anchor tools themselves are trusted.

The hosted pilot does not replace any normal CI phase. Timings for the verification primitive do
not measure replacing the full installed or strict CI lanes. A narrow
follow-up can feed the freshly rebuilt, verified current tool pair to those
existing lanes within the same invocation, avoiding redundant frozen
replays while retaining their installation, platform, and JIT checks.

### Opt-in native pilot

Each existing native CI job (Linux x86-64, macOS arm64, Intel macOS, Windows x64) runs
the optional pilot on a PR only when the checked-out merge changes
`tools/anchor_artifact.py`, `tests/anchor_artifact.py` or
`tests/anchor_artifact_native.py` relative to its first parent. Set
`anchor_artifact_pilot: true` on a controlled manual workflow run to exercise
all four native jobs explicitly. The default manual run and main pushes do
not run the pilot. No fourth check is added.

For a local native reproduction, use
`python -I -B tests/anchor_artifact_native.py windows-x86_64` or pass the
matching POSIX target. The same-worker manifest pin is for equivalence
testing only; the bundle is deleted, never published and never used as
installed or trusted CI input. The normal cold and installed checks stay
intact. Logs distinguish producer, fast verification, and independent cold
comparison wall times; none of these is a full installed-CI benchmark.

The AST reserve is measured on the immutable source that the bounded
predecessor actually compiles, not on live compiler sources. The native
transition test separately isolates the old AST ceiling: its fixture stays
below the old token and source ceilings, must be rejected with the old AST
diagnostic, and must compile and run under the verified dynamic anchor.
