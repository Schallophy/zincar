# Zincar

**Native, checked, reproducible.** Zincar is a small, self-hosting systems
language. Its compiler, assembler, bootstrap, checkout tooling and test runner
are written in Zincar, C and POSIX shell/PowerShell. No Python runtime or
Python tooling is required.

## Install from source

For Linux x86-64, Apple Silicon and Windows x64 (Git Bash with PowerShell 7),
build and install the standalone executable directly from the auditable native
source root. Clang is required only to build and link the hosted driver at
build time; Windows also needs lld and the Windows SDK. Neither Python nor
a prior Zincar compiler is required. Clone the repository and choose a directory
for the executable:

```sh
git clone https://github.com/Schallophy/zincar.git
cd zincar
mkdir -p "$HOME/.local/bin"
sh tools/bootstrap.sh --install-to "$HOME/.local/bin"
```

This one command uses a matching verified local export, or performs a full cold
bootstrap if none is available. It verifies the native package, installs only
`zincar` (`zincar.exe` on Windows), and discards the temporary package. There is no need to run `--cold` first. If you already ran it, the
installer reuses the verified result without repeating the cold build. Add
`--verbose` for the full build transcript and fingerprints. The installer never changes PATH or replaces
a different file. If the chosen directory is not on PATH, use the full path or
add it to the current shell with `export PATH="$HOME/.local/bin:$PATH"`.
Run `zincar check`, `zincar build` or `zincar run`. For JSON diagnostics and source queries, use [`zincar inspect`](docs/quickstart.md#query-the-compiler). `zincar --version` reports the
packaged version and host target; unversioned development binaries report
`development`. See the
[native distribution prerequisites](docs/native-distribution-plan.md) for
packaging and supported commands.

### Checkout installation (development and other command coverage)

Intel Mac standalone packaging is not yet supported. The following historical
checkout installer also supplies contributor tools, the full development
launcher and recovery tests on the supported hosts.

Work from the root of a full source checkout, not a staged test kit.
You need Clang/lld and a Windows SDK on
Windows x64; Apple Silicon's installed JIT uses Clang during installation.
On Windows, the installer discovers PowerShell 7, Clang/lld in standard LLVM
locations or MSYS2, and the Visual Studio/Windows Kits include and library
directories when they are not already on PATH or in the environment. Explicit
`PWSH`, `CLANG`, `LLD_LINK`, `INCLUDE`/`LIB`, `VSINSTALLDIR` or `WindowsSdkDir`
overrides cover custom toolchain locations.
See the [platform notes](spec/platform.md) for specific targets and limits.

**Linux x86-64 and macOS:**

```sh
sh tools/bootstrap.sh --install
./bin/zincar build examples/hello-checked.zcr -o hello
./hello
```

**Windows x64 (PowerShell):**

```powershell
pwsh -NoProfile -File tools\bootstrap.ps1 -Install
.\bin\zincar.cmd build examples/hello-checked.zcr -o hello.exe
.\hello.exe
```

This Windows checkout installation is Python-free: PowerShell stages and
verifies the native tools, builds the JIT runner with Clang/lld-link, and
publishes matching tools under `.build/`, not a system command or a PATH
entry. It is separate from the standalone installer above.

## Build a program or run a script

- **Build a reusable executable:** use `zincar build FILE -o PROGRAM`. The
  checkout launchers are `./bin/zincar` on POSIX and `.\bin\zincar.cmd` on Windows.
- **Run a single file:** use `zincar run FILE -- ARG...` after installation
  on Linux x86-64, Apple Silicon macOS, or Windows x64. By default the toolchain
  creates no temporary executable or build cache during this execution. On Linux
  x86-64 and Apple Silicon, `--cache` is an explicit opt-in repeat-run cache; the
  program can still write its own output files.
- **Check or optimise:** use `--safe` for the checked subset. Optimization
  runs by default; pass `--no-opt` to disable the optimization passes for
  debugging or unoptimized baselines (`--opt` remains accepted). On POSIX,
  `zincar check FILE` checks a file without writing an executable.
- **Linux x86-64, Apple Silicon macOS and Windows x64 single-binary driver:** the
  source installer builds and publishes the native executable on Linux/macOS
  when Clang is available (skipping it gracefully otherwise), and
  `./bin/zincar` validates and dispatches `check`, `build` and single-file
  `run` to it by default, with automatic fallback to the source launcher.
  For an installed valid native driver, the POSIX shell entry
  dispatches `build`, `check`, `run` (including `--cache`), `emit-elf-asm`,
  `emit-macho-asm`, `emit-c-abi`, `stack-report`, `rebootstrap`,
  `--backend=llvm` builds, `run --native --backend=llvm` and `test`
  (including `--cached` and CI strict partitions) without invoking Python.
  `zincar.pkg` / `ZINCAR_MANIFEST` defaults (`entry`, `opt`, `target`, `out`,
  `module`) are resolved natively for build/check/run/emit/stack-report/emit-c-abi.
  The POSIX launcher itself is POSIX shell; when no installed driver is usable it
  dispatches to native source tools built through `tools/checkout-tools.sh`.
  Source-JIT execution is native on Linux x86-64/AArch64 and both macOS
  architectures (`tools/jit_linux_host.c`, `tools/jit_runner.c`,
  `tools/jit_macos_intel.c`); installed manifests are validated by
  `tools/jit-status.sh`. On Windows x64,
  `sh tools/package-native.sh build --from-source` packages the
  standalone `zincar.exe` candidate; the native executable handles those
  commands with embedded standard-library sources. See
  [native distribution prerequisites](docs/native-distribution-plan.md#build-and-publish-the-native-single-binary-driver)
  for its build commands, runtime model, packaging and acceptance test;
  `./bin/zincar` remains the source bootstrap, recovery and development
  launcher. Clang is needed only when building the single executable, not at
  runtime.

Use `--help` for flags and [the script guide](docs/jit-run.md) for supported
options and differences between single-file execution and native build/run.
Use an explicit `build` when there is no installed single-file runner for
your host. The Windows implementation has its own
[installation and runtime notes](docs/jit-windows.md).

## Where to go next

| I want to… | Start here |
| --- | --- |
| Write my first program and read compile errors | [Quick start](docs/quickstart.md) |
| Look up syntax, APIs, script commands or platforms | [Reference map](docs/reference-map.md) |
| See real code | [Examples](examples/) or the [streaming JSON Lines filter](examples/jsonl-active.md) |
| Work in my own project directory | [Working outside the checkout](docs/external-projects.md) |
| Read the language rules or standard APIs | [Language specification](spec/v0.md) and [standard library](spec/stdlib.md) |
| Work on the compiler, tests or a target | [Repository map and maintainer workflow](docs/repository-map.md), [architecture](ARCHITECTURE.md), and [platform notes](spec/platform.md) |
| Format Zincar source safely and deterministically | [Formatting guide](docs/formatting.md) |
| Inspect native benchmark workloads and generators | [Benchmarks](bench/README.md) |
| Translate C libraries and maintain reproducible vendored sources | [C translation and vendored sources](docs/translation.md) |
| Work toward a one-file native release | [Native distribution prerequisites](docs/native-distribution-plan.md) |
| Understand how the native source bootstrap works | [Bootstrap specification](spec/bootstrap.md) |

## Verify or recover the toolchain

Use the unified cross-platform entry from the checkout. On Linux x86-64,
Apple Silicon macOS and Intel macOS:

```sh
sh tools/bootstrap.sh --cold
```

On Windows x64:

```powershell
pwsh -NoProfile -File tools\bootstrap.ps1 -Cold
```

The native roots stage only UTF-8 source inputs, decode the restricted seed
from the auditable hex root, and verify compiler and assembler rebuilds
without Python or preinstalled Zincar. Add `--audit` (Windows `-Audit`) for
the two-independent-root audit, `--toolchain NEW_DIRECTORY`
(`-Toolchain NEW_DIRECTORY`) to export the verified compiler/assembler pair,
`--verify-sources MANIFEST` (`-VerifySources MANIFEST`) to check an exact
source inventory, `--manifest-only` (`-ManifestOnly`) to print that inventory,
and `--verbose` (`-VerboseOutput`) for detailed output. The exported checksum
manifest covers both tools and the hash list of the exact staged text inputs.
Cold verification always rebuilds from hex, never reads cached tools, and does
not install the multi-command CLI or JIT. A successful cold run retains one
compiler/assembler export per host in `.build/cold-export/` for local installation.
Use `--cold --no-cache` (Windows `-Cold -NoCache`) to verify without retaining it.
The local installer checks the exact current staged source manifest and export
checksums; a missing, stale or damaged export causes a fresh rebuild.

The historical production snapshots and lock have been retired. For a standalone
installation, use `--install-to DIRECTORY` as shown above. To install
checkout-local development tools and JIT, use `sh tools/bootstrap.sh --install`
on POSIX or `pwsh -NoProfile -File tools/bootstrap.ps1 -Install` on Windows.
The installed toolchain is generated from verified current sources; the cold
verification itself leaves no installed CLI behind. Local export reuse is not
a fresh independent audit. The checkout
launcher itself is POSIX shell.

For ordinary checkout development on the three native POSIX hosts,
`bin/zincar` can refresh an intact, previously verified tool cache after
compatible compiler or library text edits. It builds from an isolated
snapshot of the current source manifest, verifies three compiler/assembler
generations and runs native smoke programs before recording a new receipt.
Changes to the source-root recipe or inventory, damaged receipts/tools, or
an incompatible predecessor take the genuine cold path. The explicit
source-only cold and audit commands never consume this development cache.

On Linux/macOS, the separate contributor check is
`./bin/zincar test --trust`. Windows uses the native PowerShell installer and
CLI smoke checks described above. See the
[maintainer workflow](docs/repository-map.md#verify-a-change) for the
difference between cold provenance and normal tests.

License: [MIT](LICENSE).
