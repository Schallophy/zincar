# Native release prerequisites

This is a design note, not a finished installer. The [source install](quickstart.md)
and Python launcher remain the installer/developer fallback and make no changes to the
user's PATH.

| Platform | What is available today |
| --- | --- |
| Linux x86-64 | The source installer provisions checkout-local tools under `.build/`, the installed JIT pair, and (when Clang is available) a **single native executable** built from the current compiler/assembler core and `tools/native_driver_host.c`. It handles `build`, `check` and single-file `run` with the embedded standard-library table and no runtime checkout, Python, Clang or helper files. `bin/zincar` validates and dispatches to it by default, falling back to the Python/source launcher when it is absent, stale or unsupported. |
| macOS arm64 | The same single native executable proof is available on Apple Silicon and is installed by the source installer. The Mach-O uses macOS's system libSystem (no bundled helper) and in-memory `MAP_JIT` execution for `run`; `bin/zincar` validates and dispatches to it by default with the same fallback rules. |
| Windows x64 | Source installation uses native Python and the documented Clang/lld/SDK toolchain, then publishes a local tool generation. `bin/zincar.cmd` locates the compiler, assembler, JIT helper and `lib` relative to the batch file or current checkout-local generation. There is no single-binary native entry point yet. |
| Intel macOS, Linux AArch64, experimental targets | Source installation and/or the cross-installed tool pair remain the supported paths. A cross-emission or a test runner does not count as a native, installed release. Only claim a release on hosts with an actual build-and-run acceptance test. |

## Build and use the native single-binary driver

`python3 tools/bootstrap.py --install` builds and publishes the standalone driver
automatically on Linux x86-64 and Apple Silicon macOS when Clang is found on
`PATH`. Without Clang the source installation still succeeds and prints a skip
notice; `bin/zincar` then uses the installed Python/source JIT path. Clang is
required only **at build time** to link the C-ABI driver object with the small
platform host; the resulting binary has no runtime Clang, Python or checkout
dependency. The installer publishes:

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
source version, or an unsupported host/option falls back to the Python/source
launcher, whose installed JIT manifest and tool hashes remain independently
checked. A corrupt native manifest or binary fails closed with the reinstall
command. Set `ZINCAR_NO_NATIVE_DISPATCH=1` to force the source launcher.

The same build can be performed manually from the current checkout with the
source-installed compiler. The manual flow on Linux x86-64 is:

```sh
python3 tools/bootstrap.py --install
./bin/zincar emit-c-abi tools/native_driver_cabi.zcr --raw --target=linux-x86_64 \
    --module-source tools/native_driver_core.zcr \
    --module-source compiler/stack_model.zcr \
    --module-source compiler/stack.zcr \
    --module-source compiler/as_arm64.zcr \
    --module-source compiler/as_span.zcr \
    --module-source compiler/as_symbol_sizes.zcr \
    --module-source compiler/as_branch.zcr \
    > .build/native-driver.s
clang -O2 -static -Wl,-z,noexecstack \
    tools/native_driver_host.c .build/native-driver.s -o .build/zincar-native
```

On Apple Silicon use `--target=macos-aarch64` for the emission step and link
without Linux-only flags (`clang -O2 tools/native_driver_host.c .build/native-driver.s
-o .build/zincar-native`). The previous AOT-only pure-Zincar entries
(`tools/native_driver.zcr` and `tools/native_driver_macos_arm64.zcr`) remain for the
original single-command build; the full driver uses the shared C-ABI entry above.
The host source rejects unsupported build targets with a clear compile-time error. Build-time Clang is an ordinary packaging
prerequisite on both hosts; Linux needs the usual static C runtime files, and macOS
links the system libSystem.

Copy only the resulting executable into a clean user bin directory, for example as
`zincar`, and put that directory on PATH:

```sh
mkdir -p "$HOME/.local/bin"
cp .build/zincar-native "$HOME/.local/bin/zincar"
cd /any/application
zincar build app.zcr -o app       # AOT build, writes only the requested output
zincar check app.zcr              # compile/check only, writes no files
zincar run script.zcr -- arg1 arg2
```

The native binary enables the read-only embedded standard-library table by default
(`use std.io`, `std.args`, `std.math`, `std.transcend`, `std.f64_parse`,
`std.f32_parse`, `std.option`, `std.result`, `std.time`, `std.json`, and the other
listed modules plus their internal include fragments); `--stdlib-root` remains a
debug override for filesystem standard sources. `build` and `check` still accept
`--module-source`; single-file `run` uses ordinary relative `include` files and
rejects an explicit source set, matching the installed JIT contract. Single-file
`run` also accepts the explicit opt-in `--cache` mode described in the
[installed JIT contract](jit-run.md#opt-in-repeat-run-cache). Measured
Linux x86-64 single-file run costs for the installed launcher, direct standalone
driver, Node.js and Bun are in the [single-file JIT benchmark](../bench/jit.md).

`bin/zincar` remains the Python/source launcher and recovery entry; when a valid
installed driver exists it execs the driver for supported `run`, `build` and
`check` commands, otherwise it keeps the installed JIT or source-build behavior.
The source bootstrap, frozen anchors, `seed/`, `cc/` and `asm0/` remain unchanged
as the cold-recovery path. The dispatched `build`/`check` commands write only
the requested output (no `.mkexe` sidecar cache); the Python source path keeps
its incremental build cache.

## Runtime model and script contract

The native executable contains the live compiler, assembler and embedded stdlib
entry points (`tools/native_driver_cabi.zcr` exports them through the C ABI;
`tools/native_driver_core.zcr` implements the AOT dispatcher and callable entries).
`build` and `check` delegate to that core; `run` compiles and assembles the script in
memory in forked children and executes it without touching the filesystem:

- **Linux x86-64:** the assembled ELF is validated (no writable executable LOAD, no
  interpreter, no executable stack), written into an anonymous `memfd`, sealed
  immutable and executed by descriptor (`execveat`) in a child process. No ELF file,
  cache or temporary file exists on disk.
- **macOS arm64:** the assembled freestanding Mach-O is validated and mapped in a
  child with `MAP_JIT` writable pages, committed read-execute with `mprotect`, with
  script globals on a separate non-executable writable page, then entered with the
  script's startup argv/environment block. The instruction cache is invalidated
  before entry.
- **Process boundary:** the script runs in an independent child; stdout, stderr and
  stdin are inherited, exit codes and terminating signals are propagated (a crash
  reports `terminated by signal N` and exits `128+N`), and `SIGINT` returns 130
  without a traceback. Script code is not sandboxed and may perform its own file I/O.
- **Single-file `run` options:** optimized by default (`--opt` is accepted),
  `--safe`/`--raw` select checking mode, `--stack=NMiB|compiler` selects the script
  stack reserve, `--backend=native` and the explicit host `--target` are accepted,
  and arguments after `--` are forwarded verbatim. `--cache` (with optional
  `--cache-dir=DIR` or `ZINCAR_CACHE_DIR`) enables the explicit repeat-run cache;
  without it no cache directory is created or read. Unsupported options fail before
  compilation with exit 2: non-host targets, `--backend=llvm` (LLVM remains opt-in
  with an external Clang), `--stack=auto`, `--stack-guard`, `--module-source`,
  `-o`/`--llvm-O`/`--bootstrap`, removed JIT switches, and bare `run` (reserved for
  future project mode). The legacy `run --native` cache path is not part of the
  standalone driver; use `zincar build` and execute the artifact.

The Linux host must permit executable `memfd` and descriptor execution. When policy
prohibits them, the driver reports the error and suggests an explicit build; there
is no automatic disk fallback. The kernel write-denial sandbox in tests is an
acceptance fixture, not a restriction imposed on user scripts.

## Acceptance proof

`./bin/zincar test native_driver` builds the candidate from current sources, copies
only the executable into a clean bin directory, and invokes it by name from a
separate working directory with only that bin directory in PATH. It checks the AOT
`build`/`check` path, embedded `std.io`/`std.time`/portable float providers, explicit
local module sources, directory contents and executable format, plus single-file
`run`: trivial and `std.io`/`std.math`/local-include scripts, exact argv with `--`,
an empty environment, binary stdin/stdout, separate stderr, exit codes, crash signal
propagation, `--safe`/`--raw`/`--opt`/`--stack`, failure atomicity, unsupported
option/target diagnostics, and (on Linux) `/proc/self/maps` showing read-exec only
memfd mappings with no writable-executable page. `tests/jit_linux.py` additionally
runs the copied binary under kernel filesystem write denial (Landlock or
bubblewrap), checks argv/binary stdio, crash and Ctrl-C behavior, and snapshots the
working/install/bin directories and TMPDIR to prove no cache or temp files appear.
The Linux artifact is a static ELF; the Apple Silicon Mach-O uses macOS's system
libSystem and no bundled helper.

The Python source installer, frozen anchors and full strict suite remain the
developer and recovery path; CI runs the native proof on Linux x86-64 and macOS arm64
and the installed JIT proof on all supported source hosts. The Linux installed-JIT
acceptance additionally checks default `bin/zincar` dispatch with the source JIT
tools hidden, manifest validation/fallback, and the opt-in run cache (hit/miss,
source/include and flag changes, corruption recovery, concurrent writers and the
no-write default).

## Remaining work

- **Windows x64:** a native PE host/runner using the same C-ABI core, with UTF-16
  argv/environment conversion, Windows crash/exception exit mapping, and a clean
  copied-binary acceptance test.
- **Intel macOS:** a native host entry and native acceptance execution; Rosetta is
  only a local smoke test, not an acceptance gate. Linux AArch64 also needs a native
  host build/run path rather than only a cross-installed tool pair.
- **Release artifacts and layout:** versioned artifact names, a documented install
  directory/archive layout, checksums/provenance, and broader PATH/release
  packaging guidance beyond the checkout-local installer publication and dispatch.
- **Code signing:** macOS Developer ID signing/notarization and hardened-runtime JIT
  entitlements if packaged as a hardened app, Windows Authenticode signing, and
  reproducible release builds.
- **Opt-in LLVM:** remains an external-Clang path through the source launcher; the
  single binary intentionally has no bundled LLVM or system assembler dependency.
