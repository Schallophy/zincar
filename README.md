# Zincar

**Native, checked, reproducible.** Zincar is a small, self-hosting systems
language. Its current compiler and assembler are written in Zincar and
emit native code. Programs compiled by Zincar do not require Python to
run. The native source bootstrap requires no Python; the historical checkout
installer and some development tools still use it.

## Install from source

For Linux x86-64, Apple Silicon and Windows x64 (Git Bash with PowerShell 7),
build and install the standalone executable directly from the auditable native
source root. Clang is required only to build and link the hosted driver at
build time; Windows also needs lld and the Windows SDK. Neither Python nor
a prior Zincar compiler is required. Choose an existing directory on PATH,
or create one for the executable:

```sh
mkdir -p "$HOME/.local/bin"
sh tools/package-native.sh install --from-source "$HOME/.local/bin"
```

The command verifies the native cold toolchain and package, installs only
`zincar` (`zincar.exe` on Windows), and discards the temporary package. It
never changes PATH or replaces a different file. Run `zincar check`,
`zincar build` or `zincar run` if the chosen directory is on PATH; otherwise
invoke the installed executable by its full path. See the
[native distribution prerequisites](docs/native-distribution-plan.md) for
packaging and supported commands.

### Checkout installation (development and other command coverage)

Intel Mac standalone packaging is not yet supported. The following historical
checkout installer also supplies contributor tools, the full development
launcher and recovery tests on the supported hosts.

Work from the root of a full source checkout, not a staged test kit.
You need Python 3.9 or later, with no
pip dependencies. Use native x64 Python, Clang/lld and a Windows SDK on
Windows x64; Apple Silicon's installed JIT uses Clang during installation.
See the [platform notes](spec/platform.md) for specific targets and limits.

**Linux x86-64 and macOS:**

```sh
python3 tools/bootstrap.py --install
./bin/zincar build examples/hello-checked.zcr -o hello
./hello
```

**Windows x64 (PowerShell):**

```powershell
python tools/bootstrap.py --install
.\bin\zincar.cmd build examples/hello-checked.zcr -o hello.exe
.\hello.exe
```

This checkout installation installs matching tools under `.build/`, not a
system command or a PATH entry. It is separate from the standalone installer
above.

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
  `run` to it by default, with automatic fallback to the Python/source
  launcher. On Windows x64, `sh tools/package-native.sh build --from-source` packages the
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
| Measure startup, compilation or native execution | [Developer baseline](bench/developer-baseline.md) |
| Format Zincar source safely and deterministically | [Formatting guide](docs/formatting.md) |
| Compare single-file `zincar run`, the standalone driver, Node.js and Bun | [Single-file JIT benchmark](bench/jit.md) |
| Translate C libraries and maintain reproducible vendored sources | [C translation and vendored sources](docs/translation.md) |
| Work toward a one-file native release | [Native distribution prerequisites](docs/native-distribution-plan.md) |
| Understand how the seed or source history fits in | [Bootstrap specification](spec/bootstrap.md) and [bootstrap history](docs/bootstrap-history.md) |

## Verify or recover the toolchain

The native source bootstrap is the verification entry
on Linux x86-64 and both native Mac architectures:

```sh
sh tools/bootstrap.sh --cold
```

On Windows x64:

```powershell
pwsh -File tools/bootstrap.ps1 -Cold
```

It stages only UTF-8 source inputs, decodes the restricted seed from the
auditable hex root, and verifies compiler and assembler rebuilds without
Python or preinstalled Zincar. Use `--audit` (Windows: `-Audit`) for the
two-independent-root audit, or `--toolchain NEW_DIRECTORY` (Windows:
`-Toolchain NEW_DIRECTORY`) to export the verified compiler/assembler pair.
The exported checksum manifest covers both tools and the hash list of the
exact staged text inputs.
Add `--verbose` (Windows: `-VerboseOutput`) for detailed output. The
native entry does not yet install the multi-command CLI or JIT.

The historical production snapshots and lock have been retired. The
transitional `python3 tools/bootstrap.py --cold` command delegates to the
native source entry. To install checkout-local development tools and JIT,
use `python3 tools/bootstrap.py --install` (Windows: `python tools/bootstrap.py --install`).
The installed toolchain is generated from verified current sources; the
cold verification itself leaves no installed executable behind.

For ordinary checkout development on the three native POSIX hosts,
`bin/zincar` can refresh an intact, previously verified tool cache after
compatible compiler or library text edits. It builds from an isolated
snapshot of the current source manifest, verifies three compiler/assembler
generations and runs native smoke programs before recording a new receipt.
Changes to the source-root recipe or inventory, damaged receipts/tools, or
an incompatible predecessor take the genuine cold path. The explicit
source-only cold and audit commands never consume this development cache.

On Linux/macOS, the separate contributor check is
`./bin/zincar test --trust`. Windows runs its own native
[installation/recovery suite](docs/ci-phases.md). See the
[maintainer workflow](docs/repository-map.md#verify-a-change) for the
difference between cold provenance and normal tests.

License: [MIT](LICENSE).
