# Verified native predecessor artifacts

A reusable predecessor contains the **native source-root compiler and
assembler from an exact upstream main commit**, plus the exact source
inventory. Historical production snapshot artifacts are retired with their
source chain. The native format is `zincar-native-source-v1`.

Each target (Linux x86-64, macOS arm64, Intel macOS, Windows x64) has a
separate artifact. Its canonical manifest binds the host, exact revision,
source-inventory digest and executable SHA-256 digests. There are only two
executable payloads and a source manifest. No executable belongs in Git,
and no cached installed kit, JIT runner, PR compiler, or test result is
published as a predecessor.

## Production

`trusted-anchor.yml` runs for every upstream main revision, not only for
bootstrap changes. The protected producer checks repository, branch, event
and exact revision, reconstructs the native pair independently, compares
the bytes and runs the live capacity, stack, frame and guard checks. It
publishes only after that proof succeeds. A failed cold root or gate stops
publication. The artifact name is retained for workflow compatibility;
the manifest distinguishes the native format.

## Consumption

The CI router prefers a completed successful trusted workflow run for the
exact verified PR base. While the matrix is still running, a target may use
its own independently completed successful producer job, with the exact run
attempt and checkout, proof, publication and pin-recording steps verified.
Targets with queued, running or unsuccessful producers still use the cold
path. The native job independently repeats the producer eligibility checks
and verifies the artifact metadata,
archive digest, canonical manifest pin, exact host, source identity and
payload digests. The inventory is compared against the trusted base's
actual current sources. Only verified executable bytes enter a private
reconstruction stage.

`tools/ci_fast_posix.py` reconstructs the candidate's current compiler and
assembler, compares current fixed points and executes the live policy
gates. POSIX strict and installed acceptance use independently staged
checkout layouts from those reconstructed tools. Windows runs native
reconstruction and its installed acceptance. The source-only cold root is
not replayed on the ordinary verified fast path.

An unavailable or expired trusted predecessor selects the cold path.
Bootstrap-critical changes select the cold path regardless of whether a
predecessor exists. An available artifact with contradictory provenance,
unexpected inventory or invalid digests fails closed. Neither PR metadata
nor a checkout-local tool receipt is authority to approve a predecessor.

## Independent migration acceptance

A manual run of `Native source bootstrap` with
`checkout_predecessor: true` verifies the producer and consumer from
isolated local test checkouts on the four native hosts. Its candidate
artifact is disposable and is never uploaded as a trusted upstream main
artifact. The normal native cold and installed checks remain independently
required.

See [CI phases](ci-phases.md) and the [bootstrap contract](../spec/bootstrap.md).
The legacy artifact format is retained in history for comparison with old
revisions; its historical source snapshots are not current bootstrap inputs.
