# CI phases

The platform inventory is Linux x86-64, macOS arm64, macOS x86-64 and
Windows x64. Normal shared-source pull requests run Linux x86-64 as the daily
native host. Affected native hosts are added for platform-specific changes;
the remaining jobs are visibly skipped without allocating runners.
The workflow separates two layers:

- **Normal PR fast path.** A trusted predecessor artifact is produced from an
  earlier trusted `main` commit and reused to compile the exact PR HEAD source
  into current tools on that host. The host runs the full functional test suite
  and installed acceptance against those exact-HEAD tools. The fast trust
  stage does not replay the native cold root; the independent CLI build
  fixture still covers a genuinely empty checkout.
- **Layered cold proof.** The full native source-only cold bootstrap, independent
  reconstruction, trust suite and clean source installation run on nightly and
  manual `workflow_dispatch` runs, unverified pushes to `main`, and PRs
  that touch bootstrap-critical inputs. Verified ordinary main pushes run fresh
  cold checks on selected hosts unless there is an existing full exact-tree
  proof. If the trusted predecessor is missing,
  expired, not yet produced, offline, or a bootstrap-critical recipe changes, the affected PR job prints a workflow notice and falls
  back to this cold/source path.

Both layers keep exact-head functional CI on all applicable native platforms.
The trusted router may skip all native jobs for ordinary edits to a short
allowlist of non-executable narrative documents; executable documentation,
unknown paths, deleted or non-regular inputs, and explicit cold requests
remain conservative. Skipped checks are not reported as passes. The independent
trusted main producer publishes only after its own cold and trust verification.

## Exact merged-tree reuse on main

A normal main push may avoid rerunning identical functional checks only if the
trusted scope job verifies the unique upstream merged PR, its actual tested
merge tree, the exact first parent of the push, and a completed successful CI
run with all four native jobs and the scope job successful in the same attempt.
The PR scope records these coordinates after checking the actual merge ref.
Changes to the bootstrap root, workflow, launcher or verification inputs,
partial or skipped PR checks, missing or ambiguous evidence, direct pushes, and
any tree mismatch cannot reuse a full PR proof. The main workflow instead
selects fresh cold checks using the verified push delta (all four when
unverified or bootstrap-critical). The main summary links
the reused run coordinates and explicitly marks native jobs as not rerun; the
independent Linux trusted predecessor producer still runs on every main push and
nightly/manual cold CI remains unchanged.

## Normal PR fast path

Each native job checks out the exact triggering commit once and materializes
independent phase worktrees locally with Git worktrees instead of repeated
network checkouts. On a PR, the routing job also checks out the trusted PR
base commit and resolves exact-base predecessor coordinates:

- The run must be a completed, successful `push` on `main` of the upstream
  repository id `1500105818`, with the exact PR base SHA as `head_sha` and the
  trusted `.github/workflows/trusted-anchor.yml` path.
- The effective PR base is the first parent of the exact PR merge commit
  (`github.sha`), not blindly `github.event.pull_request.base.sha`. GitHub can
  deliver an event `base.sha` that lags the main tip used for
  `refs/pull/N/merge`. The router reads the merge commit header, requires
  exactly two parents whose second is the PR head, and when the first parent
  differs from `base.sha`, accepts it only when GitHub compare metadata proves
  it is an ancestor of `main` (`ahead` or `identical`, `behind_by == 0`, and
  merge base equal to the parent) in repository id `1500105818`. It then checks
  out the router code at that verified main revision and uses it consistently
  for diff classification, predecessor discovery, the trusted-base worktree,
  artifact fetch and recipe validation. If that main parent cannot be verified,
  the job reports the reason and falls back visibly to the cold proof.
- The artifact must belong to that run's artifact list, match the exact
  per-target and per-attempt name, be unexpired, and have a matching GitHub
  SHA-256 digest. The routing job downloads and digest-checks the archive,
  enforces the bounded archive inventory/size rules in
  `tools/ci_anchor_bundle.py`, and pins the canonical manifest digest.
- The native job repeats those GitHub API checks from its own trusted-base
  worktree, downloads the archive, checks the archive digest and manifest pin,
  decodes it without unpacking to disk, and compares the native source
  inventory and contents against the exact trusted base checkout, not the
  candidate's changed sources. Any provenance or digest contradiction fails
  loudly. Unavailable predecessors and bootstrap-critical changes select the
  visible cold fallback.
- The fast verification code runs from the trusted PR base checkout, never
  from PR-modified verifier code. The exact HEAD tree is consumed as source.
  When the event's `base.sha` lags the exact merge first parent, the router
  verifies the merge parent on `main` and checks out that main revision as the
  trusted base before emitting pins and running the native jobs.
  `tools/ci_fast_posix.py` then builds the exact-HEAD compiler and assembler
  from the verified native base pair, checks current compiler/assembler
  fixed points, and runs the capacity/stack/frame/guard policy gates without
  replaying the cold source root. The resulting tools are the
  compiler-under-test for all subsequent tests. On POSIX, if the complete
  staged native source manifest and trusted bootstrap recipe files are
  byte-identical, the independently reproduced base compiler and assembler
  can be reused. The backend, optimized tools, fresh base compiler byte
  comparison, application probes and live gates still run. Changed native
  inputs retain full current-generation convergence. Independent live-tool
  translations run concurrently from the same verified compiler, then the
  new optimized assembler assembles both compiler images. The fresh base
  must still equal the verified compiler before publishing the receipt.
  The four native policy
  gates run concurrently in isolated fixture directories, with a validated
  checkout receipt and unchanged compiler and assembler bytes checked before
  and after; any gate failure fails the proof. The protected producers
  use the same independent gate execution. Windows retains its native
  reconstruction and shares the gate scheduler after publishing the verified
  generation; its current pointer and every installed tool must remain
  byte-identical. The cold installation test exercises the same scheduler.

On POSIX hosts the fast step prepares the independent strict and installed
checkouts, then runs the strict functional suite (`bin/zincar test`,
without the independent cold-root replay) and the clean installed
CLI/JIT/core acceptance concurrently in bounded lanes. One worker is
reserved for the predominantly serial installed lane; the remaining workers
execute the strict suite. For an authenticated native predecessor, the build
fixture executes all 40 prepared and invalidation assertions concurrently in
independent verified checkouts (9 invalidation and 31 CLI assertions), then
compares their build artifacts byte-for-byte. The four
empty-checkout cold assertions and cold/warm output comparison are explicitly
reported as not run. The protected main predecessor producer exercises the
real cold CLI fixture as its second independent source-root reconstruction,
compares the two compiler and assembler images and retains the live gates.
Default, trust and cold suites still execute all three fixture roles and compare
their outputs. The full POSIX suite already includes the native
single-binary AOT proof, so no separate repeat is needed. Native test fixtures
write directly using create/write/close, retaining fresh inode and error
semantics. Each native suite reports its wall time. Ordinary installed native
fixtures on supported single-binary hosts use the validated installed
executable, with wrapper/direct byte and execution parity checked in both
optimization modes and explicit module imports. Wrapper, LLVM, and other
contract-specific tests retain their original entry points. macOS arm64 uses
`tests/jit.py --with-core --prepared-root` relocation/acceptance against the prepared install
instead of repeating `bootstrap --install`. Linux and both macOS hosts use a
shared four-worker extra-test schedule against the same prepared exact-HEAD
tools. The seven independent float groups and LLVM checks share one inventory;
host-specific regression tasks retain their previous assertions, including
the conditional Rosetta probes. Linux ABI and contract fixtures are scheduled
independently rather than as long serial groups. Every scheduled task records its actual exit
status and elapsed time. A missing result or nonzero exit fails the native
check. Linux keeps the Python 3.9 floor for the primary fast path and runs the Python 3.12 cold/zscan lane only in the cold proof.

Windows x64 reconstructs and natively verifies the exact-HEAD Win64 pair
from the verified base predecessor. A fast Windows install then
stages disposable source roots, builds only the fresh JIT runner, publishes
the verified generation atomically, and runs the real installed CLI,
publication, cache, JIT, COFF/C ABI and core lanes concurrently. It avoids the
from-source `bootstrap --install` rebuild and its full failed-compiler rebuild
recovery test; those remain in the cold proof.

## Measured fast vs cold timings

These historical measurements precede the production-anchor retirement and come from real `Zincar CI` runs on the four hosted
runners. Job wall time is `startedAt` to `completedAt` from the Actions API;
phase times are the step/supervisor prints in the job logs.

| Platform | Pre-refactor cold PR (run `50729920882`, `a4fe8fb`) | Fast trusted predecessor (six all-fast runs after #174) | Cold main/PR proof after #174 (runs `50779512542`, `50774249070`) |
| --- | ---: | ---: | ---: |
| Linux x86-64 | 346 s | 146–235 s (median 172 s) | 251–396 s |
| macOS arm64 | 337 s | 140–173 s (median 160 s) | 234–287 s |
| macOS x86-64 (Intel) | 418 s | 261–368 s (median 302 s) | 454–466 s |
| Windows x64 | 453 s | 149–223 s (median 190 s) | 206–231 s |

The six all-fast PR runs were `50733844117`, `50737485009`, `50740785038`,
`50753825219`, `50755767070` and `50783290926`. For run `50783290926` (PR #187,
base `e484820`), the phase breakdown was:

- **Linux x86-64 — 155 s total.** Trusted fetch 2 s; `verify-current` rebuild
  17.7 s; concurrent strict(2) + installed lanes 70.3 s (fast step 88.0 s);
  extra native/LLVM/ABI/contract lanes 35 s; CI tool unit tests 12 s.
- **macOS arm64 — 173 s total.** Trusted fetch 3 s; `verify-current` 15.7 s;
  concurrent strict + installed lanes 103.4 s (fast step 124 s); extra lanes
  33 s.
- **macOS x86-64 — 337 s total (the critical path).** Trusted fetch 4 s;
  `verify-current` 50.3 s; concurrent strict(2) + installed lanes 220.1 s
  (fast step 274 s); extra LLVM/Intel parity tests 43 s. The installed
  acceptance lane's core contract took about 195 s on the Intel runner.
- **Windows x64 — 155 s total.** Trusted fetch 8 s; `verify-current` rebuild of
  the exact-HEAD pair 26.3 s; fast installed acceptance 127.6 s (parallel
  core/native lanes 89.1 s); Windows phase tests 5 s.

For comparison, main push `50779512542` (`e484820`) ran the cold proof in
251 s (Linux), 287 s (macOS arm64), 454 s (macOS x86-64) and 231 s (Windows):
its largest phases were the clean source install/core contract (87–224 s), the
Intel live rebuild (224 s), and the Linux dual cold bootstrap plus full
`--trust --strict` suite (50 s + 53 s). Bootstrap-critical PR `50774249070`
took 396 s (Linux), 234 s (macOS arm64), 466 s (macOS x86-64) and 206 s
(Windows); the final #188 cold PR run `50801837158` (which changed the recipe
input `bin/zincar`) took 466 s, 256 s, 414 s and 214 s respectively.

The main remaining fast-path critical path is the Intel macOS job: its
nearly sequential `verify-current` rebuild (~45–55 s) and strict/installed
acceptance lanes (~170–220 s), followed by ~43 s of extra tests. The remaining
cold-path overhead is dominated by from-source installation/Intel receipt
rebuild and dual cold bootstraps, which is why the fast path keeps those in the
layered cold proof instead of repeating them on every PR. Producer timing can
still cause a visible cold fallback when a PR runs during the roughly 3–4
minutes after a `main` push before `trusted-anchor.yml` finishes that exact
base.

## Cold/layered proof

The cold proof runs the existing phases on all four platforms:

- Linux x86-64: the full historical source proof on the Python 3.9 floor,
  concurrent independent native source export (without a Python bootstrap)
  and Python 3.12 zscan smoke. Compare the resulting current compiler and
  assembler bytes before accepting either lane. Keep the clean source install
  and installed JIT/core
  acceptance, full `bin/zincar test --trust -j 4`, and extra tests.
- macOS arm64: source-only cold bootstrap, clean source install with installed
  JIT/core acceptance, full `--trust`, and extra tests.
- macOS x86-64: the same-job Intel cold verification/preparation path,
  verified live installation/rebuild, independent strict/trust suite and Intel
  seed/Mach-O parity.
- Windows x64: cold bootstrap and full source installation with installed
  CLI/JIT/ABI/core and publication/recovery checks running concurrently.

A cold proof is mandatory on `push` to `main` unless the exact merged tree
qualifies for trusted full PR proof reuse (the protected predecessor producer
still runs), the scheduled nightly run,
manual `workflow_dispatch`, when PR routing is unavailable or unverified, and
when PR changes touch any bootstrap-critical input. The audited classes in
`tools/ci_platforms.py` cover frozen recipe inputs, bootstrap/seed/anchor
directories and pins, `cc/`, `asm0/`, `rt/`, `ir/`, `limits/`,
`compiler/limits.zcr`, `examples/hello.zcr`, launchers (`bin/zincar`,
`zincarc`), tool policy/gates, Windows cold/bridge sources, the native
`.github/workflows/ci.yml` and `.github/workflows/trusted-anchor.yml`
workflows, CI/trust scripts, the build fixture and suite runner, and anchor/bootstrap tests. Normal compiler,
library and test changes use the fast path. Edits to unrelated workflow files
(for example `translation.yml` or the standalone cross-build pilots) still
select all four native checks because they are unclassified paths, but they do
not force the cold proof: they cannot alter the native fast path or the
trusted predecessor producer, so they may use an exact-base trusted predecessor
after the normal provenance and recipe checks.

Every job publishes a `CI route` notice and summary row stating whether the
verified trusted-predecessor fast path or the cold proof ran and why. A
present artifact whose GitHub metadata, archive inventory, manifest or digest
is inconsistent fails closed; it is not silently skipped.

## Source installs, JIT and platform contracts

The clean-installed contract still runs the real source installer when the
cold layer executes, and the fast layer runs the same installed acceptance
against exact-HEAD tools rebuilt from the trusted predecessor. Installed
acceptance runs native core programs in a temporary area, checks exact
stdout/stderr/status and public CLI behavior, and exercises the installed JIT
on all four hosts. Windows also checks generation publication/recovery, cmd.exe
quoting and hosted COFF/C ABI checks. Linux must prove filesystem writes are
denied for the installed script command: it checks Landlock first and
provisions bubblewrap only if Landlock is unavailable and bubblewrap is absent.
The native test fails if neither backend can actually enforce write denial.

The Linux x86-64, macOS arm64 and Intel macOS strict-source checkout keeps
strict/trust, native and LLVM backend gates, object formats/C ABI and platform
feature tests. macOS keeps the existing Rosetta notice and conditional native
tests. The installed Mac step keeps read-only/sandbox behavior, relocation,
bridge publication, errors, signals and no tool-cache writes.

Intel macOS uses GitHub's `macos-15-intel` runner on every pull request. The
common phases reject non-Intel and translated processes. To run the matrix on
demand, dispatch `Zincar CI` (`gh workflow run ci.yml --ref branch`); manual
dispatch uses the full cold proof.

## Which PRs run each native check?

Pull requests have a small auxiliary Ubuntu **CI scope** check. It runs the
routing and predecessor-discovery scripts from the PR's **base commit** (or
the verified exact merge first parent when GitHub's event `base.sha` lags it),
not from the PR's code. It verifies the exact merge commit and both parents,
then compares its tree to that base. A rename counts both the retired path and
the new path, so a change from one platform to another exercises both. The four
native check names stay the same. GitHub can skip an unaffected job before
allocating its native runner; a skipped check is not a test execution. The
Actions run Summary and the router's notices show **Skipped (not run)** or
**Scheduled (not a test result)** for each platform, plus the exact merge base
used. Check the native job itself for its actual result and fast/cold route.

The exact native-only files listed in
[`tools/ci_platforms.py`](../tools/ci_platforms.py) can narrow CI. For example,
editing the standalone Windows JIT runner runs Windows; editing the Apple
Silicon JIT runner runs macOS arm64. macOS-wide changes select both macOS
arm64 and macOS x86-64. A fixture used exclusively by the native Intel seed
parity check selects macOS x86-64; shared Mach-O and Rosetta inputs are not
made Intel-only. Ordinary regular compiler, library, example and test source
edits select Linux; explicit shared backend owners add Windows or macOS arm64.
Source bootstrapping, frozen inputs, workflow or router files, or unknown
paths run all four. A missing router, failed fetch,
moved PR merge ref or unverified diff also runs all four with the cold proof.
Verified single-revision main pushes use the same path policy, but execute
fresh cold proof on selected hosts when full exact-tree reuse is unavailable.
Scheduled and manual workflow runs still run full cold proof on all four.
The Linux AArch64 pilot remains separate with its existing
narrow path-filtered PR and manual triggers.

## Trusted predecessor production and provenance

`trusted-anchor.yml` runs Linux on every push to `main` (no path filter) and
all four hosts on manual dispatch, with a concurrency group keyed by the exact revision so every
pushed main revision gets a run. Its producer job is restricted to repository
id `1500105818`, `refs/heads/main`, and `push`/`workflow_dispatch`; PRs and
forks have no authority to publish. Pinned action SHAs and artifact upload
remain unchanged, with 90-day retention (each archive is about 1 MiB).

Before upload, `tools/ci_anchor_producer.py` builds the artifact and runs an
independent source-only cold build plus byte-for-byte comparison of the
resulting current compiler and assembler. A cold or trust failure stops that
target before upload, so main never advances a bad next predecessor. PR jobs
discover the artifact for their exact base SHA. When discovery at scope
finds no pin, an eligible native job retries once from its verified exact-base
checkout, since its producer may have completed while the runner queued.
The retry requests only its own target and passes the pin to the same full
artifact verifier. An unavailable artifact after retry still produces the
visible cold fallback instead of using a mutable "latest" artifact.

## Native cold preparation

The four hosts run independent native source-root and installed verification;
the two POSIX Mac architectures share the normal strict path. Linux also
compares the native pairs produced by the two retained acceptance interpreter
versions and executes zscan. Windows separately verifies its installed native
generation and the policy gates. The cold source checkout does not acquire
a checkout-local tool cache.

## Native predecessor migration proof

A manual `Native source bootstrap` workflow run with
`checkout_predecessor: true` exercises local native predecessor production
and exact-current reconstruction on all four hosts. The producer is run on
a separate local checkout, the consumer verifies its exact source identity
and reconstructs a different local revision. The test runs functional and
installed acceptance without uploading the private fixture as a trusted
main predecessor. Bootstrap-critical changes still run the full cold proof.

## Intel macOS AOT cross-build

Linux x86-64 and macOS arm64 can cross-build standalone Intel executables
with the native CLI:

```sh
zincar build app.zcr --target=macos-x86_64 -o app-intel
```

The compiler and bundled assembler run on the build host. The output is
an x86-64 Mach-O, not a program that can run directly on Linux. The
default build does not need a macOS SDK or Clang linker. This applies to
the standalone native backend, not hosted C ABI, LLVM linking or JIT.

Both daily build hosts check the public command, named and binary stdout
output, and Mach-O headers. On macOS arm64, Rosetta additionally runs the
images if available. For an end-to-end transfer test, dispatch
`gh workflow run intel-cross-aot.yml --ref branch`: it executes the
actual Linux- and Apple-Silicon-built files on the same untranslated
Intel Mac runner. PRs touching this handoff workflow or its verifier also
run it; unrelated PRs keep one ordinary check per host.
