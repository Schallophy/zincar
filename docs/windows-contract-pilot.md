# Windows source-install contract experiment

This supervised Windows x64 job never publishes or restores artifacts and
does not change the ordinary CI policy. The hosted experiment is a push only
to the exact `experiment/windows-contract-parallel` branch (no PR needed),
with reviewed main `72ee023c7887504571576faa60a6c13b087591b6` fixed as its
source base. Alternatively, run it locally from its reviewed checkout on native x64 Windows with Python
3.12, Git and the Windows x64 Clang/SDK:

```powershell
python -I -B tests/ci_snapshot_windows_test.py
python -I -B tests/ci_main_snapshot_native.py --target windows-x86_64 --base-checkout <clean-exact-checkout> --base <exact-sha> --compare-windows-contracts
```

The direct arm is a docs-only merge. The rebuild arm changes actual compiler
help, which its freshly rebuilt compiler must print. Independently cold-built
compiler and assembler must match byte for byte. The reproducible runner is
built twice from that same source and also compared byte for byte; each lane
checks the three digests against a receipt bound to the exact synthetic merge
and native target, publishes once using the normal Windows publisher, then
checks all three installed images. Worker children start behind a Job Object
barrier and use independent canonical stage, cache, TEMP/TMP and log roots.
They do not mutate the source checkout or the other lane's installation.
The lane roots are allocated directly under canonical runner temp, outside the
deeper receipt tree. This preserves the original long-filename zscan growth
fixture without making the experimental path exceed the Win32 path limit.

| Group | Checks |
| --- | --- |
| Core lane | First publication, directory/selector fault fixtures, installed hello, bad app preserving working image, native CLI/cache (including logical imports and source receipts), stdin assembler/parity, real tools, installed native core and the core suite's IR |
| Native lane | Another isolated first publication and hello, installed JIT/no-write behavior, previous generation compatibility and alternate selectors, safe-buffer and borrow rejection/IR, native f64, COFF interoperability, hosted C ABI and byte-exact C ABI strings |
| Full cold control | Original complete native installation contract, seed tamper rejection, deliberately broken compiler recovery preserving prior runnable install, and invalid selector refusal |

Run the same two active lanes serial and concurrently, changing ordering between
direct and rebuild workloads. The measured active window includes worker
startup, source staging and both publications; it excludes baseline artifact
production, independent cold verification, shared preparation, queue, checkout
and full recovery. The logged runner build is part of candidate preparation,
while its independent rebuild is part of the control. Per-worker first install
and the full control's recovery tail are reported separately. The active lanes
do not claim full recovery or end-to-end PR wall time. Separate full control
preserves the expensive recovery checks and is always required by this experiment.

## Actual pull-request clock

The separate **Windows x64 / optional real PR timing** job runs for a
same-repository PR into `main` whose head starts with
`experiment/windows-snapshot-sample-`. It verifies the GitHub merge commit's
ordered parents against the exact PR base and head. Workflow/setup/unknown
changes, tests, and absent/currently expired approval use visibly labelled
full cold build, native source installation, and recovery; the first PR
introducing these files necessarily takes this full-control route. A changed
manifest, unexpected producer, malformed archive, or transport error is a
failure, not a cache miss. Normal four-platform required CI is unchanged;
its Windows cold and recovery are not silently replaced.

A separate owner decision is needed before any prebuilt executables are
published, especially on a public repository. This consumer adds no publisher,
cache-writer, release, or artifact upload. An approved publisher would have
to live on independently reviewed main, only run via a maintainer-initiated
`workflow_dispatch` there, and produce an immutable artifact named
`zincar-windows-x64-<exact-main-sha>`. A maintainer must independently verify
an additional clean cold compiler and assembler build and deterministic JIT
runner before approving the exact run, attempt, artifact ID and manifest
digest through the repository-owned `ZINCAR_WINDOWS_PILOT_APPROVAL` variable
(JSON keys `base`, `run`, `attempt`, `artifact`, `manifest`). The checked
producer workflow path is `.github/workflows/ci-approved-windows-snapshot.yml`;
the script refuses other producer identities. The expected canonical JSON
manifest uses format `zincar-exact-main-windows-tools-v1`, exact `base`,
`target: windows-x86_64`, base input `closure`, role
`approved-current-three-tools`, and `tools` with sha256 values for the
three flat files `compiler`, `assembler`, `runner`. No PR may write an
artifact or choose its own authority.

After the inert trial harness is adopted and the owner authorizes one artifact,
a docs-only sample branch based on the exact pinned main exercises direct use;
a separate compiler-source sample exercises rebuild/convergence with that base
pair and the common unchanged Windows runner. Both run the same native parallel
contract proven in the push-only pilot. Compare the job's completion time to
the triggering GitHub run creation time, including queue/checkout/setup, with
queue (`run.created_at` to job `started_at`) and the logged eligibility,
verified fetch, exact-current preparation, and native parallel phases visible.
Read the actual GitHub job metadata; never equate the Python timing line with
wall time or claim fast-route numbers before a native hosted run.
