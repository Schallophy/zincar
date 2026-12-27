# Native release prerequisites

This is a design and packaging note, not a signed installer. The
[source install](quickstart.md) and source checkout launcher remain the installer and
recovery fallback and make no changes to the user's PATH.

| Platform | Standalone single-binary driver | Source install / recovery |
| --- | --- | --- |
| Linux x86-64 | **Available.** One native executable handles `build`, `check` and single-file `run` from the live C-ABI compiler/assembler core, embedded standard-library table and `tools/native_driver_host.c`. No runtime checkout, Python, Clang or helper files. The source installer builds and publishes it when Clang is found; `bin/zincar` validates and dispatches to it by default, falling back to the native source launcher when it is absent, stale or unsupported. | `sh tools/bootstrap.sh --install`; `bin/zincar` remains the developer launcher, recovery entry and dispatcher during migration. |
| macOS arm64 | **Available.** Same single executable proof with system libSystem and in-memory `MAP_JIT` execution for `run`. The source installer publishes it and `bin/zincar` dispatches with the same fallback rules. | `sh tools/bootstrap.sh --install`; Clang is needed at build/install time only. |
| Windows x64 | **Available as a packaged standalone candidate.** One native PE (`tools/native_driver_host_windows.c` plus `tools/native_driver_windows_cabi.zcr` / `_core.zcr`) handles `build`, `check` and in-memory PE `run` with a Win32 runtime bridge and embedded stdlib. No runtime Python, Clang, checkout, helper files or temporary executable. | `pwsh -File tools/bootstrap.ps1 -Install` and `bin/zincar.cmd`; Python is not required. PowerShell 7, Clang/lld and the Windows SDK are needed for source installation. `sh tools/package-native.sh build` packages the standalone binary for Git Bash users. |
| Intel macOS | **Not yet available.** Source installation and the installed Intel JIT runner remain supported, but there is no hosted x86-64 Mach-O C ABI (`spec/c-abi.md`). See [remaining gaps](#intel-macos-and-linux-aarch64-gaps). | Supported source/JIT path; Rosetta is a local smoke test, not an acceptance gate. |
| Linux AArch64 | **Not yet available.** Cross-built compiler/assembler/JIT packages and the installed JIT path remain supported; source bootstrap, hosted C ABI and standalone host packaging are not implemented. | Cross-installed tool pair (`docs/linux-aarch64-cross.md`). |

Only hosts with a native build-and-run acceptance test claim standalone
support. A cross-emitted output or an emulator run is not a native release.

## Build and publish the native single-binary driver

The driver links the live compiler, assembler and embedded standard-library
table from the current checkout with a small platform host. Clang is required
**at build time**; the resulting binary has no runtime Clang, Python or
checkout dependency. The C host rejects unsupported build targets with a clear
compile-time error.

On Linux x86-64 and Apple Silicon macOS, `sh tools/bootstrap.sh --install`
builds and publishes the standalone driver automatically when Clang is found on
`PATH`. Without Clang the source installation still succeeds and prints a skip
notice; `bin/zincar` then uses the installed source JIT path. The
installer publishes:

```text
.build/
  zincar-native
  native-driver.json
```

`native-driver.json` records the schema, host target, a content hash of every
source/tool input compiled into the driver, and the SHA-256 and size of
`zincar-native`. `bin/zincar` validates this manifest, executable mode and
binary hash (plus the checkout source hash) on every invocation and never
builds, repairs or writes these files at execution time. Valid installations
dispatch `run`, `build` and `check` to the standalone binary; absence, a stale
source version, or an unsupported host/option falls back to the source
launcher, whose installed JIT manifest and tool hashes remain independently
checked. A corrupt native manifest or binary fails closed with the reinstall
command. Set `ZINCAR_NO_NATIVE_DISPATCH=1` to force the source launcher.

The recommended standalone-package build is `tools/package-native.sh`, which
also records provenance and checksums (see
[release packaging](#release-packaging-versioning-checksums-and-verification)):

```sh
sh tools/bootstrap.sh --install            # Windows (PowerShell): pwsh -File tools/bootstrap.ps1 -Install
sh tools/package-native.sh build              # writes dist/zincar-native-<version>-<target>/
sh tools/package-native.sh verify dist/zincar-native-<version>-<target>
```

For hosts with standalone packaging support, the native source bootstrap
can build the package without installing any predecessor or using a
historical anchor. For direct source installation into an existing directory
on PATH, use:

```sh
sh tools/bootstrap.sh --install-to <existing-PATH-directory>
```

The command builds and verifies the same native source package in a private
temporary directory, publishes only the executable, and discards that package.
No separate `--cold` step is needed. If a matching local cold export is available,
the installer validates the exact staged source manifest and tool checksums and
reuses it. The package records `local-source-export` provenance; this is local
installation convenience, not independent fresh cold evidence. Explicit
`tools/package-native.sh build --from-source` and `install --from-source` always
rebuild from hex and retain `native-source` provenance. Use `--verbose` with
the bootstrap entry for the full build transcript and package fingerprints.
To retain a reproducibility package instead, use the separate commands:

```sh
sh tools/package-native.sh build --from-source dist
sh tools/package-native.sh verify dist/zincar-native-<version>-<target>
sh tools/package-native.sh install dist/zincar-native-<version>-<target> <existing-PATH-directory>
```

Installation publishes only the verified standalone executable into the
chosen directory, refuses to replace a different file, and does not change
PATH or system files.

On Windows, use PowerShell 7. The native `pwsh -File tools/bootstrap.ps1 -Install`
entry discovers Clang, lld-link and the standard Visual Studio/Windows Kits
include and library directories when they are not already on PATH or in the
environment; missing prerequisites name the component to install or repair,
and the JIT runner is compiled and published without Python. The native bootstrap
rebuilds and checks the compiler and assembler in an isolated directory,
then links the standalone driver with Clang and lld-link rather than relying
on a one-step compiler-driver temporary file. This mode rejects an unverified
GCC fallback before starting the cold build. It requires no prior Zincar,
Python, historical source anchors or installed tool cache.
The package includes `BOOTSTRAP_SOURCE_SHA256SUMS` and records the full
source-manifest, compiler and assembler SHA-256 fingerprints. These are
reproducibility and integrity records, not a signature or proof of upstream
authenticity. The installed-pair package command remains available for
development and does not claim a fresh source rebuild.
Standalone driver availability is still limited to the supported packaging
hosts in the table; native compiler cold verification itself covers four
hosts.

On Windows run the shell commands from Git Bash; `package-native.sh` uses the
installed generation under `.build/windows-x86_64/` or explicit
`ZINCAR_C1`/`ZINCAR_AS` overrides, and discovers Clang/lld (and the Visual
Studio/Windows Kits include and library paths) from PATH, standard LLVM
locations, MSYS2, or `%ProgramFiles%`/`%ProgramFiles(x86)%`. Custom installs
can set `CLANG`, `LLD_LINK`, `PWSH`, `INCLUDE`, `LIB`, `VSINSTALLDIR`/`VCINSTALLDIR`/
`VCToolsInstallDir` or `WindowsSdkDir`/`UniversalCRTSdkDir`. Failed Windows
compile/link steps name the tool and include/library expectation. The packaged
layout is:

```text
zincar-native-<version>-<target>/
  bin/zincar                 # bin/zincar.exe on Windows x86-64
  LICENSE
  native-manifest.json
  SHA256SUMS
```

The equivalent manual steps from the checkout root are below. On Linux x86-64:

```sh
sh tools/bootstrap.sh --install
./bin/zincar emit-c-abi tools/native_driver_cabi.zcr --raw --target=linux-x86_64 \
    --module-source tools/native_driver_core.zcr \
    --module-source tools/native_cli_policy.zcr \
    --module-source compiler/stack_model.zcr \
    --module-source compiler/stack.zcr \
    --module-source compiler/as_arm64.zcr \
    --module-source compiler/as_span.zcr \
    --module-source compiler/as_symbol_sizes.zcr \
    --module-source compiler/as_branch.zcr \
    > .build/native-driver.s
clang -c .build/native-driver.s -o .build/native-driver.o
clang -O2 -c tools/native_driver_host.c -o .build/native-host.o
clang -static -Wl,-z,noexecstack .build/native-host.o .build/native-driver.o \
    -o .build/zincar-native
```

On Apple Silicon use `--target=macos-aarch64` for the emission step and link
without Linux-only flags (`clang .build/native-host.o .build/native-driver.o
-o .build/zincar-native`). Compiling the assembly to a fixed object name keeps
the local symbol table reproducible instead of embedding a random temporary
object name.

On Windows x64, the C host links a COFF C-ABI object built with the internal
host-runtime bridge instead of the POSIX forked core. The installed
`zincar1.exe` emits it directly (the public source launcher does not expose the
internal `--c-host-runtime` switch):

```sh
# From Git Bash or another POSIX shell on Windows x64 with the SDK toolchain.
TOOLS=.build/windows-x86_64/$(tr -d '\r\n' < .build/windows-x86_64/current)
"$TOOLS/zincar1.exe" tools/native_driver_windows_cabi.zcr \
    --target=windows-x86_64 --emit=coff-asm --c-abi --c-host-runtime \
    --source-cwd="$(cygpath -m "$PWD")" \
    --module-source=tools/native_driver_windows_core.zcr \
    --module-source=tools/native_cli_policy.zcr \
    --module-source=tools/windows_io_policy.zcr \
    --module-source=tools/windows_file_ops.zcr \
    --module-source=tools/windows_host_clock.zcr \
    --module-source=tools/windows_host_io.zcr \
    --module-source=compiler/stack_model.zcr \
    --module-source=compiler/stack.zcr \
    --module-source=compiler/as_arm64.zcr \
    --module-source=compiler/as_span.zcr \
    --module-source=compiler/as_symbol_sizes.zcr \
    --module-source=compiler/as_branch.zcr \
    > .build/native-driver.s
clang --target=x86_64-pc-windows-msvc -O2 -c tools/native_driver_host_windows.c \
    -o .build/native-host.obj
clang --target=x86_64-pc-windows-msvc -c .build/native-driver.s \
    -o .build/native-driver.obj
clang --target=x86_64-pc-windows-msvc -fuse-ld=lld \
    -Xlinker -entry:wmainCRTStartup -Xlinker -Brepro \
    .build/native-host.obj .build/native-driver.obj -o .build/zincar-native.exe
```

The previous AOT-only pure-Zincar entries (`tools/native_driver.zcr` and
`tools/native_driver_macos_arm64.zcr`) remain for the original single-command
build; the full driver uses the shared C-ABI entry above. `--c-host-runtime`
is an internal build mode: the C-ABI object calls host-supplied `zc_host_*`
functions (Win64 C calling convention) for the supported logical syscalls
instead of emitting Win32 imports. Ordinary Windows `emit-c-abi` output still
rejects freestanding syscalls as documented in `spec/c-abi.md`.

## Install and use the standalone binary

Copy only the resulting executable into a clean user bin directory, for example
as `zincar` (`zincar.exe` on Windows), and put that directory on PATH:

```sh
mkdir -p "$HOME/.local/bin"
cp .build/zincar-native "$HOME/.local/bin/zincar"
# Windows PowerShell example:
# New-Item -ItemType Directory -Force "$env:LOCALAPPDATA\Programs\zincar\bin" | Out-Null
# Copy-Item .build\zincar-native.exe "$env:LOCALAPPDATA\Programs\zincar\bin\zincar.exe"
cd /any/application
zincar build app.zcr -o app             # AOT build, writes only the requested output
zincar check app.zcr                    # compile/check only, writes no files
zincar run script.zcr -- arg1 arg2
```

On Windows `zincar build app.zcr` defaults to `app.exe` beside the source;
`-o -` writes the PE bytes to stdout. The executable enables the read-only
embedded standard-library table by default (`use std.io`, `std.args`,
`std.math`, `std.transcend`, `std.f64_parse`, `std.f32_parse`, `std.option`,
`std.result`, `std.time`, `std.json`, and the other listed modules plus their
internal include fragments); `--stdlib-root` remains a debug override for
filesystem standard sources. `build` and `check` still accept
`--module-source`; single-file `run` uses ordinary relative `include` files
and rejects an explicit source set, matching the installed JIT contract.
Single-file `run` also accepts the explicit opt-in `--cache` mode described in
the [installed JIT contract](jit-run.md#opt-in-repeat-run-cache). The historical
launcher benchmark has been retired; current JIT behavior and release
checks are documented in [jit-run.md](jit-run.md) and exercised by native CI.

`bin/zincar` remains the source launcher, recovery entry and
dispatcher. On Linux/macOS it execs a valid installed driver for supported
`run`, `build` and `check` commands, otherwise it keeps the installed JIT or
source-build behavior; the dispatched `build`/`check` commands write only the
requested output (no `.mkexe` sidecar cache), while the source path
keeps its incremental build cache. The source bootstrap, the frozen `seed/`
restricted snapshot and the native roots under `bootstrap/native/` remain
unchanged as the cold-recovery path. The
native binary and the packaging directory are the single-file release
candidate path, not a replacement installer. Keep the source installer
available when an unsigned candidate is insufficient for your environment.

## Runtime model and script contract

The native executable contains the live compiler, assembler and embedded
stdlib entry points (`tools/native_driver_cabi.zcr` /
`tools/native_driver_windows_cabi.zcr` export them through the C ABI;
`tools/native_driver_core.zcr` and `tools/native_driver_windows_core.zcr`
implement the callable entries). The Windows hosted path operations (delete, create directory, change directory,
rename, open, create, append and exclusive create) live in
`tools/windows_file_ops.zcr`. The formatter shares the same Win32 open call
and dynamically sized conversion while retaining its error mapping. File
attribute queries and normalization are also implemented in Zincar; only
writing the existing caller-owned stat record remains in the C adapter. The
shared two-pass current-directory query is also in Zincar; the wide and UTF-8
allocations retain their original C ownership and conversion contract. The
Windows output-path guard resolves and compares full path spellings in Zincar;
failed or incomplete resolution refuses the build instead of assuming paths
are different. The guard is lexical and does not establish filesystem identity.
Process ID, one-shot sleep, monotonic and realtime Win32 clock queries live
in `tools/windows_host_clock.zcr`; only the existing raw realtime record
copy remains in the C boundary. Ordinary Win32 read/write calls, standard-handle
resolution and partial-write progress now live in `tools/windows_host_io.zcr`.
The C host still owns the capture buffers and checks the original raw buffer
subrange before lending an opaque synchronous token to the host I/O module.
Their opaque UTF-16 conversion tokens are created and released by the C adapter;
Zincar never dereferences them, and preserves the original Win32 error before
releasing the allocation. `build` and `check` delegate to that core;
`run` compiles and assembles the script in memory and executes it without
touching the filesystem.

- **Linux x86-64:** the assembled ELF is validated (no writable executable
  LOAD, no interpreter, no executable stack), written into an anonymous
  `memfd`, sealed immutable and executed by descriptor (`execveat`) in a child
  process. No ELF file, cache or temporary file exists on disk.
- **macOS arm64:** the assembled freestanding Mach-O is validated and mapped in
  a child with `MAP_JIT` writable pages, committed read-execute with
  `mprotect`, with script globals on a separate non-executable writable page,
  then entered with the script's startup argv/environment block. The
  instruction cache is invalidated before entry.
- **Windows x64:** the C host converts UTF-16 `wmain` arguments to UTF-8 for
  the compiler and preserves the original UTF-16 script argv for the Win32
  command-line block. `build`/`check` run the compiler and assembler on a
  large-reserve worker thread; the compiler's COFF assembly/IR stdout and the
  assembler's stdin/stdout are in-memory buffers connected through the
  `zc_host_*` runtime bridge (no fork/exec, pipes or temporary files). File
  paths are converted between UTF-8 and UTF-16 around Win32 file APIs;
  `zcr_exit` returns through a `setjmp`/`longjmp` exit boundary. `run`
  validates the small Zincar PE layout, maps the image read-write, patches its
  whitelisted Win32 imports and relocations, commits headers read-only, `.text`
  read-execute and `.reloc` read-only (`VirtualProtect` +
  `FlushInstructionCache`), and enters the script on a thread with its
  requested stack reserve. Script globals remain in a separate writable
  non-executable `.rdata` region. Synchronous faults map to shell-style codes
  (access violation/stack overflow 11 -> 139, illegal instruction 4 -> 132,
  divide by zero 8 -> 136) with `zincar: JIT script terminated by signal N`
  on stderr; Ctrl-C exits 130. The script runs in the driver process, like
  the installed Windows JIT runner, so a fatal fault terminates that
  invocation with the mapped exit code.
- **Process boundary (POSIX):** the script runs in an independent child;
  stdout, stderr and stdin are inherited, exit codes and terminating signals
  are propagated (a crash reports `terminated by signal N` and exits `128+N`),
  and `SIGINT` returns 130 without a traceback. Script code is not sandboxed
  and may perform its own file I/O.
- **Single-file `run` options:** optimized by default (`--no-opt` disables optimization; `--opt` is accepted),
  `--safe`/`--raw` select checking mode, `--stack=NMiB|compiler` selects the
  script stack reserve, `--backend=native` and the explicit host `--target` are
  accepted, and arguments after `--` are forwarded verbatim. `--cache` (with
  optional `--cache-dir=DIR` or `ZINCAR_CACHE_DIR`) enables the explicit
  repeat-run cache; without it no cache directory is created or read.
  Unsupported options fail before compilation with exit 2: non-host targets,
  `--backend=llvm` (LLVM remains opt-in with an external Clang),
  `--stack=auto`, `--stack-guard`, `--module-source`, `-o`/`--llvm-O`/
  `--bootstrap`, removed JIT switches, and bare `run` (reserved for future
  project mode). The legacy `run --native` cache path is not part of the
  standalone driver; use `zincar build` and execute the artifact.

The Linux host must permit executable `memfd` and descriptor execution. When
policy prohibits them, the driver reports the error and suggests an explicit
build; there is no automatic disk fallback. The kernel write-denial sandbox in
tests is an acceptance fixture, not a restriction imposed on user scripts.

## Release packaging, versioning, checksums and verification

`tools/package-native.sh build [OUT_DIR]` (default `OUT_DIR=dist`) builds the
host driver candidate from the installed tool pair, writes the versioned
directory layout above, and prints its path. This mode fingerprints private
copies of the supplied or installed compiler and assembler, requires no
`bootstrap.lock`, and records `bootstrap_kind: supplied-pair`. It does not
assert that these tools came from an independently cold-built source root.
Use `build --from-source` for that proof. `ZINCAR_NATIVE_VERSION` may set an
explicit release version; otherwise the version contains the source or
supplied-pair fingerprint prefix and the 12-character commit when Git
metadata is available. `native-manifest.json` records:

- schema, name, version, target, full source commit and `compiler_anchor`
  (the full source-manifest fingerprint for `native-source` or the full
  combined tool fingerprint for `supplied-pair`);
- both tool SHA-256 fingerprints, with a source-manifest fingerprint and
  `BOOTSTRAP_SOURCE_SHA256SUMS` only for a fresh native source build;
- the build-time Clang toolchain version line;
- the executable relative path and each payload file's SHA-256 and size.

`SHA256SUMS` covers `LICENSE`, `bin/zincar`/`bin/zincar.exe` and
`native-manifest.json` in standard `hash  path` form. Builds are deterministic
for the same sources and toolchain: emitted assembly and C host sources are
compiled to fixed object names, Linux omits ELF build IDs with
`-Wl,--build-id=none`, and Windows links with lld `/Brepro`. `build` writes into
a temporary sibling directory and moves the complete package into place only
after success.

`tools/package-native.sh verify PACKAGE_DIR` checks `SHA256SUMS` and the
manifest fields/layout. On the matching host it then copies only the
executable into a clean bin directory and runs `check`, `build`, built-program
execution, single-file `run` with arguments, embedded-stdlib output and an
invalid-source diagnostic with `PATH` restricted to that directory (and no
Python, Clang or checkout), checking that the working, temporary and bin
directories do not change. On a different host it performs checksum/manifest
verification only and reports that clearly.

Overrides for CI scratch roots are `ZINCAR_TOOLS_DIR` (default `.build`),
`ZINCAR_C1`, `ZINCAR_AS` and `CLANG`. Unsupported hosts fail with the exact
remaining gap instead of cross-packaging a foreign target.

### Signing, notarization and Authenticode

CI and `package-native.sh` produce **unsigned release candidates**; they do
not claim signed or notarized artifacts. Signing is a separate release step
that must run after building and before final checksum/provenance
publication; recompute `native-manifest.json` and `SHA256SUMS` after signing
so the manifest describes the distributed bytes.

- **macOS:** ad-hoc linker signatures (when produced on Apple Silicon) are not
  Developer ID distribution. A public macOS release needs a Developer ID
  Application certificate, `codesign --force --options runtime --timestamp
  --sign "Developer ID Application: ..." --entitlements zincar.entitlements
  bin/zincar`, then notarization with `xcrun notarytool submit` and
  `xcrun stapler staple`. A hardened-runtime build that executes script pages
  through `MAP_JIT` needs the `com.apple.security.cs.allow-jit` entitlement
  (and a reviewed decision on `com.apple.security.cs.allow-unsigned-executable-memory`
  only if the implementation no longer relies solely on `MAP_JIT`/W^X);
  `com.apple.security.cs.disable-library-validation` is not required for the
  system libSystem/kernel32-only runtime. Test the signed/notarized binary on
  a clean Mac, including `run`, before publishing.
- **Windows:** Authenticode signing is not performed in CI. A public release
  needs a code-signing certificate (EV or standard as appropriate); sign with
  `signtool sign /fd sha256 /tr <timestamp-url> /td sha256 /a bin\zincar.exe`
  (or `/f cert.pfx /p ...` in a protected release job), verify with
  `signtool verify /pa /v bin\zincar.exe`, then regenerate the manifest and
  `SHA256SUMS`. An unsigned candidate remains usable but may trigger
  SmartScreen or download warnings; do not label it signed.

## Acceptance proof

`./bin/zincar test native_driver` builds the candidate from current sources,
copies only the executable into a clean bin directory, and invokes it by name
from a separate working directory with only that bin directory in PATH. It
checks the AOT `build`/`check` path, embedded `std.io`/`std.time`/portable
float providers, explicit local module sources, directory contents and
executable format, plus single-file `run`: trivial and
`std.io`/`std.math`/local-include scripts, exact argv with `--`, an empty
environment, binary stdin/stdout, separate stderr, exit codes, crash signal
propagation, `--safe`/`--raw`/`--opt`/`--stack`, failure atomicity, unsupported
option/target diagnostics, and (on Linux) `/proc/self/maps` showing read-exec
only memfd mappings with no writable-executable page. On packaged targets,
it uses the first of two fresh, independent builds of the
packaging directory, checks its exact layout/manifest/checksum list and
runs `package-native.sh verify` in a clean environment to prove byte-identical
reproducibility.
On Windows x64, `pwsh -NoProfile -File tools/bootstrap.ps1 -Install` and
`sh tools/package-native.sh build --from-source` build and verify the packaged
standalone driver with Clang/lld and the Windows SDK. The native driver handles
embedded standard modules, explicit module sources, argv quoting, binary stdio,
option diagnostics and crash/exit mapping without a runtime Python, Clang or
checkout dependency.

The native source installer, checkout smoke checks and full strict suite form the
developer and recovery path; CI runs the native proof on Linux x86-64, macOS arm64
and macOS x86-64, and the Windows checkout smoke checks on Windows x64. Packaging
candidates remain unsigned unless a separate release process signs them.

## Intel macOS and Linux AArch64 gaps

These targets are intentionally not claimed and the packaging script exits
with the gap instead of faking a build:

- **Intel macOS (`macos-x86_64`):** ordinary compilation, source installation
  and the installed Intel Mach-O JIT runner (`tools/jit_macos_intel.c`) exist,
  and `bin/zincar`/`zincar-as` build native Intel tools. Hosted source emission
  supports Intel Mach-O in both backends. The source installer builds an
  independent native AOT driver for `build` and `check`, and the existing
  clean-environment AOT acceptance runs on native Intel. The public launcher
  continues to use the existing installed JIT runner for `run`; standalone
  Intel `run`, the run cache, and the full single-binary release package are
  not claimed. The packaging script continues to reject `Darwin/x86_64`
  until the complete standalone CLI and its genuine native acceptance are ready.
- **Linux AArch64 (`linux-aarch64`):** cross-emitted AArch64 ELFs, the
  cross-installed compiler/assembler/JIT package and installed JIT checks are
  supported, but native source bootstrap is not. `compiler/main_core.zcr`
  explicitly rejects `--c-abi` on Linux AArch64 and the host C driver has no
  Linux AArch64 target branch. The gap is a hosted AArch64 ELF C ABI (Linux
  symbol rules, x0-x7/v0-v7 argument transport and stack alignment inside the
  existing AArch64 emitter, plus the C ABI regression executed on real
  AArch64), supported Linux syscall/runtime coverage needed by compiler and
  assembler (for example directory iteration/locks/clocks are currently
  rejected or absent in the Linux AArch64 syscall table), either a native
  source bootstrap or a verified cross-build packaging flow for the driver,
  and a host C implementation of stack switching plus anonymous ELF execution
  (the existing Linux `memfd`/`execveat` model). The ARM64 pilot workflow can
  host the real execution gate, but it is not one of the four default CI
  platforms; only add it to the supported matrix after that gate is green.
- **Signed release pipeline:** macOS Developer ID signing/notarization and
  Windows Authenticode signing remain release-engineering work; see the
  templates above.
- **Opt-in LLVM:** remains an external-Clang path through the source launcher;
  the single binary intentionally has no bundled LLVM or system assembler
  dependency.

## Host-source migration

Keep one Zincar CLI model rather than translating each platform host separately.
The first shared component is `tools/native_cli_policy.zcr`: native CLI hosts
use its static command descriptions and the ordinary build/check parsers share
its exact option names, while preserving platform-specific command availability.
Prefix and value handling remain with the existing parsers until a proven text
view can be passed through both paths. The native drivers still use the existing
host layer.

The next migration targets command options and ordinary filesystem, environment,
and process interfaces. Reuse the existing standard modules where their contracts
match; cover portable behaviors on all supported hosts before replacing C calls.
The execution runtime remains an explicit, independently verified boundary; ordinary
safe code must not acquire the ability to execute arbitrary memory as a side effect
of the migration.

Completion means the installed CLI builds without compiling a C host on each
supported native target, preserves build/check/fmt/run behavior, and continues to
pass independent cold bootstrap and platform acceptance. Removing C source is
not the same as removing operating-system library dependencies.
