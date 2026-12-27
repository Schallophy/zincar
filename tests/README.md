# tests/ — native contract suites

The test tree is Python-free. Every contract is a Zincar program or a deterministic
fixture consumed through the public CLI. Tests do not import compiler internals; the
runner compiles each suite with the installed current toolchain and executes it in a
private scratch directory.

## Running the tests

```sh
./bin/zincar test              # full strict run (parallel by default)
./bin/zincar test --fast       # quick mode: front / backend / selfhost
./bin/zincar test --cached     # inputs unchanged and the last full run passed: return at once
./bin/zincar test -j 1         # serial
./bin/zincar test math         # run a single named suite
./bin/zincar test --list       # list the runner's suites
./bin/zincar test --trust      # also verify the independent source-root toolchain and trust gates
./bin/zincar test --keep-scratch
```

On Windows, install the checkout tools first:

```powershell
pwsh -NoProfile -File tools\bootstrap.ps1 -Install
.\bin\zincar.cmd build examples\hello-checked.zcr -o hello.exe
.\hello.exe
pwsh -NoProfile -File tests\windows-installed-acceptance.ps1
```

The installed Windows acceptance script runs the real checkout CLI in an isolated
copy of its verified tool generation. It exercises native and LLVM builds with
optimization on and off, both run modes, hosted C ABI fixtures (including exact
linked string bytes and named modules), and recovery after a rejected source
rebuild. The C ABI checks require Clang, lld, and the Windows SDK; missing tools
fail the check rather than skip it. Hosted file and clock acceptance calls the
production Windows FFI exports with real scratch files, UTF-8 paths, clocks,
process IDs and handle reads/writes. The Linux `native_driver` suite additionally exercises deterministic mock
foreign adapters to verify error capture, release paths and integer boundary
cases in both native and LLVM modes.

The native source bootstrap itself is verified with `sh tools/bootstrap.sh --cold`
on Linux/macOS and `pwsh -NoProfile -File tools/bootstrap.ps1 -Cold` on Windows.

## Layout

| Path | Purpose |
| --- | --- |
| `runner.zcr` | Suite table, scheduling, strict static checks and trust-gate launch |
| `lib/suite.zcr` | Shared process, file and assertion helpers for suite programs |
| `*.zcr` | Contract suites for lexer, parser, lowering, optimizer, backends, runtime, libraries, target formats and diagnostics |
| `fixtures/` | Deterministic source, IR, assembly, binary and C-ABI fixtures used by the suites |

The `acceptance.zcr` suite is the native acceptance corpus. It builds and
runs maintained fixtures in checked optimized and unoptimized modes, covers stdin,
file, append, lock, zscan/zjq/zcat, time, encoding and SHA-256 contracts, and compiles
inline ownership, safety and diagnostics rejection matrices.

`tools/build-fixture.sh` creates isolated source trees for the build suite so cold
builds, warm cache reuse and invalidation do not leak into the active checkout.
`tools/native-trust-gates.sh` independently rebuilds the source pair and runs the
native capacity, stack, frame and guard gates (`tools/capacity-gate.sh`,
`tools/stack-gate.sh`, `tools/frame-gate.sh`, `tools/guard-gate.sh`).

## What is allowed

Tests invoke artifacts through the documented command line. Structural assertions,
expected diagnostics, exit codes and byte-exact stdout/stderr are inline in each
suite. No generated golden snapshots are stored.

## Contributing a check

Add focused behavioral assertions to the relevant suite or a new `tests/<name>.zcr`
row in `runner.zcr`. Keep expected values inline, avoid relying on host timing, use
new output paths for executables that will be re-executed, and update specification
or documentation text when behavior changes.
