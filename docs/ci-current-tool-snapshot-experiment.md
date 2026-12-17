# CI experiment: exact-base current-tool snapshots

This is a **local supervised experiment**, not an installed feature, not
a release artifact, and not used by default CI. It demonstrates whether
an already approved current compiler and assembler can avoid repeating
historical self-bootstrap while preserving the tested source identity.
The frozen-anchor artifact trial is separate.

## What each route actually proves

| Route | Exact tested merge | Work performed |
| --- | --- | --- |
| `direct` | Effective Git input tree matches PR base | Verify the exact-base current pair and its byte hashes; use that pair to compile/assemble/run a native probe. |
| `rebuild` | Supported live compiler/library changes | The same verified base pair is a bootstrap input only. Compile the changed-source tools, require three current compiler generations and both assembler builds to agree, then execute a probe built by the new pair. |
| `full` | Requested full validation, unexplained path, policy/frozen input change, unresolved Git merge, unsupported experiment host, or absent authorized snapshot | Invoke the original isolated cold bootstrap. |
| error | Snapshot exists but pin, target, base, closure, role or bytes differ, or rebuilt tools fail to converge | Fail visibly. Do not silently select the stale tools or label the outcome as a cold fallback. |

The key is exact native target, producer/base commit, tool role, and
the conservatively bound effective input tree. The digest includes Git
mode, blob or gitlink identity and full path, not timestamps. Only ordinary
regular prose under `docs/` and `spec/`, plus independent data under
`tests/fixtures/` and `tests/golden/`, are excluded. Source-only staging
does not copy these excluded directories, so the produced tools must build
without them. Source archives without an independently proved Git identity
are not accepted by this experiment. Source and older frozen mode are never
replaced by an unofficial locally modified compiler.

The prototype covers the **anchored current compiler and assembler pair**.
It does not claim parity with the optimized launcher, JIT component
publication, native Windows or Intel current-snapshot rebuild, the full
strict suite, or any installation/recovery path. Prototype execution is
limited to Linux x86-64 and Apple Silicon, while measurements must name the
host actually exercised. A future fast gate can pass a same-job ephemeral
receipt to freshly staged installed and strict phases, preserving all their
user-facing acceptance checks. Do not bypass or reinterpret their distinct
tool roles; keep the original complete independent path for main, manual,
scheduled/release and guarded changes. Passing a trusted pair is not
permission to trust anyone's previous test results.

## Reproduce locally

Use a fresh canonical checkout of the exact main revision and a separate
disposable checkout of the exact PR merge (with both Git parents). The
producer and consumer script must come from the approved prototype checkout.
Save the printed manifest digest independently, not by hashing whatever
file happens to exist in a downloaded artifact directory. Do not run this
with a pin copied from an untrusted PR or artifact.

```sh
python3 -I -B tools/ci_main_snapshot.py --source /fresh/main-worktree \
  produce "$BASE_SHA" /scratch/exact-main-pair

python3 -I -B tools/ci_main_snapshot.py --source /fresh/pr-merge-worktree \
  route "$BASE_SHA" "$PR_HEAD" "$PR_MERGE"

python3 -I -B tools/ci_main_snapshot.py --source /fresh/pr-merge-worktree \
  exercise "$BASE_SHA" "$PR_HEAD" "$PR_MERGE" /scratch/exact-main-pair \
  --manifest-sha256 "$INDEPENDENTLY_RECORDED_PIN" --compare-cold
```

The optional comparison requires actual resulting compiler and assembler
bytes to match an independently cold-reconstructed pair. The local phase
time includes snapshot verification, source staging, compilation (where
rebuilding) and running the probe, but not an Actions download or the
unchanged acceptance suite. Record producer cost separately. A hosted A/B
must report per-phase times, each platform's median/p90 required job wall
time and the maximum across selected native platforms. Keep queue and
router times observable separately; don't report a phase benchmark as the
total required-check time.

## Approval requirements before connecting CI

Committing a new pin for every current snapshot changes main SHA, immediately
desynchronizing that exact-SHA snapshot. For hosted use, under separate
review, place authority outside the snapshot and tracked pin updates; for
example, GitHub Artifact Attestations from a version-pinned main-only
producer. Verify the archive's signed subject, the canonical repository,
the exact approved producer workflow and digest, source `refs/heads/main`,
the exact PR base source digest, and a GitHub-hosted runner **before** using
any member. Incoming workflow metadata is not permission by itself. Validate
the bounded archive inventory, byte hashes, target, closure and tool role
independently. A scheduled refresh can cover expiration; unless there is also
a validated production run for new main SHAs, daily refresh alone leaves a
cache miss any time main advances between runs. An older snapshot of an
unrelated main SHA may never become current by “latest successful” lookup.

All trust policies live in a separate canonical base checkout; PR workflows
may not upload to a namespace used for trusted snapshots. A missing artifact
uses full cold validation; retrieval errors and authorization mismatches
stay visible. The current prototype has no signing, network or upload path.

## Supervised Actions A/B

The opt-in pilot is separate from required CI. Site maintainers may dispatch
it on main, or open a same-repository PR touching the pilot. It runs Linux
x86-64, macOS arm64 and Windows x64; the normal Intel cold path is unchanged.
Intel is still on the critical path for shared PRs, so this pilot cannot
establish a four-platform two-minute result. The next Intel validation must
boot and sign its current pair on a native Intel host, then prove real
Intel JIT installation, native core and full strict semantics with that
receipt against independent Intel cold source.
It does not fetch, publish or attest any artifact. The entire comparison uses
one native worker per host and a disposable source-only build of its exact
main/PR base. Test merges are created inside that worker solely for the pilot:
a documentation-only edit and a compiler help diagnostic change whose real
invocation must expose the new text. Its three affected source snapshots
(tokens, AST and expanded source) and Linux self-image hash are prepared
only in scratch using the independently cold-built pair. The oracle step
fails if other files change, runs outside measured arms, and feeds the
same byte expectations to both arms. No production golden is changed. No benchmark edits are pushed.

For each workload, cold and candidate tools must match byte-for-byte before
a receipt can enter downstream tests. Their installed and strict controls
use independent source roots. Both arms run the same installed core/JIT
contracts, including real Windows publication, native COFF/C ABI and recovery,
Linux write denial and macOS relocated/read-only execution. POSIX arms run
the full strict semantic suite; the cold arm also runs ordinary trust
diagnostics (S4/S10), while receipt preparation and native convergence are
recorded in the snapshot arm. Windows does not claim the POSIX strict runner;
its normal native install/recovery harness is retained. Platform supplemental
CI jobs that are not part of these tested harnesses are unchanged and not
included in pilot timings. Compare prepare + downstream total across arms;
the occasional producer and independent control overhead are listed
separately, and are not part of the hypothetical fast path. A single pilot
run does not establish a production speed target.
