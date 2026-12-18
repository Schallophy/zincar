# CI phases

The platform inventory is Linux x86-64, macOS arm64, macOS x86-64 and
Windows x64. Normal pull requests get one visible `Zincar CI` job for each.
Each job checks out the exact triggering commit into independent phase
roots. The cold and clean-installed phases never share a build cache or
bootstrap receipts:

| Phase | Shared contract | Platform-specific acceptance |
| --- | --- | --- |
| Cold source bootstrap | Native host matches the matrix, no preexisting checkout-local tools, rebuild from frozen source, discard cold outputs | Windows native handoff and generation checks are part of its existing cold bootstrap. Linux keeps the Python 3.9 floor and explicit frozen-input audit. |
| Clean source install and core CLI | Real source install, run native core programs in a temporary area, exact stdout/stderr/status, public CLI checks | The installed JIT runs on Linux x86-64, macOS arm64 and Intel, and Windows x64. Windows also runs generation publication/recovery, cmd.exe quoting and hosted COFF/C ABI checks. |

A third, independent `strict-source` checkout on Linux and macOS keeps
strict/trust, native and LLVM backend gates, object formats/C ABI and
platform feature tests. Linux keeps all primary checks on Python 3.9 and
switches once to Python 3.12 for a fourth independent checkout:
cold bootstrap, confirming cleanup, then a native zscan build and smoke.
macOS keeps the existing Rosetta notice and conditional native tests.
The installed Mac step keeps read-only/sandbox behavior, relocation,
bridge publication, errors, signals and no tool-cache writes.

Intel macOS uses GitHub's `macos-15-intel` runner on every pull request.
The common phases reject non-Intel and translated processes. The strict
phase executes native Mach-O output from both the frozen Python compiler
(through the seed assembler) and the current self-hosted pipeline. Linux
cross-assembly and the macOS arm64 Rosetta smoke remain supplementary;
neither is a substitute for the native Intel check. To run the matrix on
demand, dispatch `Zincar CI` (`gh workflow run ci.yml --ref branch`).

The installed JIT contract in `tests/jit_contract.py` accepts launcher
adapters; it runs actual scripts for arguments, Unicode, binary I/O, exit
status and optional cache snapshots on the JIT-capable hosts.
The Linux runner must prove filesystem writes are denied for the installed
script command: it checks Landlock first and provisions bubblewrap only if
Landlock is unavailable and bubblewrap is absent. The native test fails if
neither backend can actually enforce write denial. Windows tests installed
CMD and the native runner under Win64, including crash isolation, unchanged
checkout and working trees, and a deliberately unusable temp location.

For local use from a fresh checkout without `.build/`:

```sh
python3 -I -B tests/ci_source_install.py cold macos-aarch64
python3 -I -B tests/ci_source_install.py installed macos-aarch64
```

Use `linux-x86_64`, `macos-x86_64` or `windows-x86_64` on the
matching native platform.
A target/host mismatch is an error, never a skip. Windows continues to
stage its install/recovery in disposable directories. Linux source
installation writes its tools into that checkout, so rerun from a new one
rather than deleting an existing work cache.

The visible normal-PR check names are `Linux x86-64`, `macOS arm64`,
`macOS x86-64` and `Windows x64` in the `Zincar CI` workflow. Individual acceptance phases
and supplements remain identifiable as steps within each check.

## Which PRs run each native check?

Pull requests have a small auxiliary Ubuntu **CI scope** check. It runs
the routing script from the PR's **base commit**, not from the PR's code.
It verifies the exact merge commit and both parents, then compares its
tree to that base. A rename counts both the retired path and the new
path, so a change from one platform to another exercises both. The
four native check names stay the same. GitHub can skip an unaffected
job before allocating its native runner; a skipped check is not a test
execution. The Actions run Summary and the router’s notices show
**Skipped (not run)** or **Scheduled (not a test result)** for each
platform. Check the native job itself for its actual result.

Only the exact native-only files listed in
[`tools/ci_platforms.py`](../tools/ci_platforms.py) can narrow CI. For
example, editing the standalone Windows JIT runner runs Windows;
editing the Apple Silicon JIT runner runs macOS arm64. macOS-wide changes
select both macOS arm64 and macOS x86-64. A fixture used exclusively by
the native Intel seed parity check selects macOS x86-64; shared Mach-O
and Rosetta inputs are not made Intel-only. Changes to shared compiler
sources (even a backend with a platform in its filename), source
bootstrapping, frozen inputs, workflow or router files, or unknown paths
run all four. A missing router, failed fetch, moved PR merge ref or
unverified diff also runs all four. Pushes to main and manual workflow
runs still run all four. The Linux AArch64 pilot remains separate with
its existing narrow path-filtered PR and manual triggers.

## Intel macOS predecessor reuse

For an eligible PR, the native Intel job can reuse the frozen
predecessor pinned by the trusted base. The runner verifies the archive
and manifest before using them, then runs strict tests and native
installed acceptance, including JIT. Look for the completed
**Verified Intel predecessor, strict tests and clean installed acceptance**
step to distinguish reuse from a full cold run. The green Intel
platform check alone does not tell you which path ran.

Ineligible changes, main pushes, manual runs and an unavailable pinned
artifact take the source path. A present artifact with invalid metadata
or a mismatched digest fails verification; it is not silently trusted.

When considering a new allowlist entry, check cross-target tests, the
bootstrap chain and other platforms' installation inputs first. Naming
a file after a platform is not proof of isolation.


## Optional frozen-anchor comparison

The [frozen-anchor artifact pilot](frozen-anchor-artifacts.md) is a local
comparison on Linux x86-64, macOS arm64 and Windows x64. It is selected
when a PR changes the artifact producer/verifier or its two acceptance
tests, or when `anchor_artifact_pilot` is enabled in a manual run. Those
PR paths are not platform-only, so routing still runs all four native
jobs. Intel macOS runs its ordinary cold, installed and strict verification;
only the optional artifact comparison is not supported there.

The pilot creates disposable artifacts and compares them with a separate
cold-source run. It does not publish an artifact, reuse it in another CI
phase, or replace any ordinary source-only check.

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
