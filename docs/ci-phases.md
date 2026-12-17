# CI phases

The platform inventory is Linux x86-64, macOS arm64, macOS x86-64 and
Windows x64. Normal pull requests get one visible `Zincar CI` job for each.
Each job checks out the exact triggering commit into independent phase
roots. The cold and clean-installed phases never share a build cache or
bootstrap receipts:

| Phase | Shared contract | Platform-specific acceptance |
| --- | --- | --- |
| Cold source bootstrap | Native host matches the matrix, no preexisting checkout-local tools, rebuild from frozen source, discard cold outputs | Windows native handoff and generation checks are part of its existing cold bootstrap. Linux keeps the Python 3.9 floor and explicit frozen-input audit. |
| Clean source install and core CLI | Real source install, run native core programs in a temporary area, exact stdout/stderr/status, public CLI checks | Linux x86-64, macOS arm64 and Windows x64 also run the installed JIT. Intel macOS does not implement installed JIT. Windows also runs generation publication/recovery, cmd.exe quoting and hosted COFF/C ABI checks. |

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
status and optional cache snapshots on the three JIT-capable hosts.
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


## Optional frozen-anchor comparison

The [artifact pilot](frozen-anchor-artifacts.md) compares an ephemeral
local artifact with a separate cold-source run on Linux x86-64, macOS
arm64 and Windows x64. It runs when a PR changes the artifact
producer/verifier or its two test files, or when
`anchor_artifact_pilot` is enabled on a manual run. Intel macOS
keeps its ordinary cold, installed and strict checks; only this optional
comparison is not supported there. The pilot publishes nothing, shares
no cache with other CI phases, and does not replace cold verification.
