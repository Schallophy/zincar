# CI phases

The required platform inventory is Linux x86-64, macOS arm64 and Windows
x64. The source matrix runs two separate jobs per platform, not two
steps that reuse one tool cache:

| Phase | Shared contract | Platform-specific acceptance |
| --- | --- | --- |
| Cold source bootstrap | Native host matches the matrix, no preexisting checkout-local tools, rebuild from frozen source, discard cold outputs | Windows native handoff and generation checks are part of its existing cold bootstrap. Linux keeps the Python 3.9 floor and explicit frozen-input audit. |
| Clean source install and core CLI | Real source install, run native core programs in a temporary area, exact stdout/stderr/status, public CLI checks | Windows runs existing staged installation, generation publication/recovery, installed cmd.exe quoting and hosted COFF/C ABI checks. Apple Silicon and Linux x86-64 run installed JIT and then reuse the installed pair for core. |

The supplementary Linux/macOS workflows keep strict/trust, native and
LLVM backend gates, object-format/C ABI checks and platform feature tests.
Linux still has a separate Python 3.12 cold cleanup and zscan test: it
checks a fresh public driver can install its own tools after cold tooling
was discarded. macOS keeps the optional native Intel job and its existing
Rosetta notice/conditional coverage. The shared installed Mac lane keeps
sandbox/read-only behavior, relocation, bridge publication, error handling,
signals and no tool-cache writes.

The installed JIT contract in `tests/jit_contract.py` accepts launcher
adapters; it runs actual scripts for arguments, Unicode, binary I/O, exit
status and optional cache snapshots. Apple Silicon and Linux tests call it.
The Linux runner must prove filesystem writes are denied for the installed
script command: it checks Landlock first and provisions bubblewrap only if
Landlock is unavailable and bubblewrap is absent. The native test fails if
neither backend can actually enforce write denial. Windows only runs
native core/CLI for now; the matrix explicitly reports its JIT port as
pending.

For local use from a fresh checkout without `.build/`:

```sh
python3 -I -B tests/ci_source_install.py cold macos-aarch64
python3 -I -B tests/ci_source_install.py installed macos-aarch64
```

Use `linux-x86_64` or `windows-x86_64` on the matching native platform.
A target/host mismatch is an error, never a skip. Windows continues to
stage its install/recovery in disposable directories. Linux source
installation writes its tools into that checkout, so rerun from a new one
rather than deleting an existing work cache.

The previous platform-specific cold and install check display names move
to `Zincar CI` under `Cold source bootstrap / …` and
`Clean source install and core CLI / …`. If branch rules are configured
to require checks, use those new contexts plus the relevant supplement
contexts.
