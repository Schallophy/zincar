# Developing Zincar on macOS

Zincar is native on Apple Silicon and Intel macOS. No Python runtime is used by the
bootstrap, checkout installer, launcher, compiler, assembler or test suites.

## Prerequisites

- POSIX shell and the Xcode command-line tools (`clang`, `make`, macOS SDK)
- `pwsh` is not needed on macOS
- Windows builds additionally need lld and the Windows SDK, but those are not required here

## Bootstrap and checkout installation

For a standalone installation on Apple Silicon, create a directory on PATH and
run `sh tools/bootstrap.sh --install-to DIRECTORY`. That command reuses a
matching local cold export or performs cold verification if necessary. The commands below are for independent source
verification and checkout-local development tools.

```sh
sh tools/bootstrap.sh --cold       # fresh source verification; retain local export
sh tools/bootstrap.sh --install    # build checkout-local tools and JIT under .build/
./bin/zincar test --trust          # full strict suite plus independent source-root trust gates
```

`bin/zincar` is a POSIX shell launcher. It validates the installed native driver and
dispatches supported commands to it; otherwise it uses native source tools built from
the current checkout. Source-JIT execution is native on both macOS architectures.

## Running suites

```sh
./bin/zincar test --list
./bin/zincar test macho target front backend driver
./bin/zincar test -j 4
```

Mach-O target tests validate generated artifacts and run them on matching macOS hosts.
Intel artifacts can also be built on Linux and transferred to an Intel macOS runner as
shown in `.github/workflows/intel-cross-aot.yml`.

## Targets

| Host | Default target |
| --- | --- |
| Apple Silicon | `macos-aarch64` |
| Intel | `macos-x86_64` |
| Linux x86-64 | `linux-x86_64` |

Explicit `--target=` values select any supported backend output. macOS output uses
ad-hoc code signatures and the deployment ABI checked by the target suites.
