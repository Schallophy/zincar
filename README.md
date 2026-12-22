# Zincar

**Native, checked, reproducible.** Zincar is a small, self-hosting systems
language. Its current compiler and assembler are written in Zincar and
emit native code. Programs compiled by Zincar do not require Python to
run; Python is used for source bootstrapping and supporting tools.

## Install from source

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

Installation is local to this checkout: it installs matching tools under
`.build/`, not a system command or a PATH entry. This is a source
distribution, not a standalone one-binary installer.

## Build a program or run a script

- **Build a reusable executable:** use `zincar build FILE -o PROGRAM`. The
  POSIX driver is `./bin/zincar`; the Windows driver is `.\bin\zincar.cmd`.
- **Run a single file:** use `zincar run FILE -- ARG...` after installation
  on Linux x86-64, Apple Silicon macOS, or Windows x64. By default the toolchain
  creates no temporary executable or build cache during this execution. On Linux
  x86-64 and Apple Silicon, `--cache` is an explicit opt-in repeat-run cache; the
  program can still write its own output files.
- **Check or optimise:** use `--safe` for the checked subset and `--opt`
  to enable optional optimisations. On POSIX, `zincar check FILE` checks
  a file without writing an executable.
- **Linux x86-64, Apple Silicon macOS and Windows x64 single-binary driver:** the
  source installer builds and publishes the native executable on Linux/macOS
  when Clang is available (skipping it gracefully otherwise), and
  `./bin/zincar` validates and dispatches `check`, `build` and single-file
  `run` to it by default, with automatic fallback to the Python/source
  launcher. On Windows x64, `sh tools/package-native.sh build` packages the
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

The new native source-only bootstrap entry is available for verification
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
experimental native entry does not yet install the multi-command CLI or JIT.

The existing historical-anchor verification remains available during
migration. Run `python3 tools/bootstrap.py --cold` on Linux/macOS or
`python tools/bootstrap.py --cold` on Windows. This starts with only
sources, verifies the frozen chain and discards the temporary outputs.
It shows progress and total elapsed time; add `--verbose` for anchor timings,
artifact fingerprints, and regression output. It does not repair or install
anything. To install a working pair, run `--install` as above.

On Linux/macOS, the separate contributor check is
`./bin/zincar test -j 4 --strict --trust`. Windows runs its own native
[installation/recovery suite](docs/ci-phases.md). See the
[maintainer workflow](docs/repository-map.md#verify-a-change) for the
difference between cold provenance and normal tests.

License: [MIT](LICENSE).
