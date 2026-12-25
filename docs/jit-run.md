# Installed single-file JIT run

## Command contract

On Apple Silicon or Intel macOS and Linux x86-64, after source installation:

```sh
python3 tools/bootstrap.py --install
zincar run ./script.zcr -- arg1 "arg two"
```

On Windows x64, install with `python tools/bootstrap.py --install` and run
`bin\zincar.cmd run script.zcr -- arg1 "arg two"`. See
[Windows installation and usage](jit-windows.md) for Clang/SDK requirements.

The same single-file `run` contract is also available from the standalone native
single-binary driver on Linux x86-64, Apple Silicon macOS and Windows x64. On
Linux/macOS the source installer builds and publishes it automatically when
Clang is found (skipping gracefully otherwise); `bin/zincar` validates its
manifest/source hash and dispatches `run`, `build` and `check` to it by
default, falling back to the Python/source launcher when it is absent, stale
or unsupported. On Windows x64, build the packaged standalone candidate with
`sh tools/package-native.sh build`. The binary embeds the compiler, assembler
and standard-library table (no runtime Python, Clang or checkout), uses
anonymous sealed `memfd` execution on Linux, `MAP_JIT` in-memory execution on
macOS arm64, and validated in-memory Win32 PE mapping with RX code/RW data and
exception exit mapping on Windows x64, and writes no cache or temporary files
without the explicit opt-in `--cache`. Build commands are in
[native distribution prerequisites](native-distribution-plan.md#build-and-publish-the-native-single-binary-driver).
A corrupt installed native driver or manifest fails closed with reinstall
guidance; set `ZINCAR_NO_NATIVE_DISPATCH=1` to force the Python/source
launcher. On that binary, `run` rejects non-host targets, external LLVM,
`--stack=auto`,
`--stack-guard`, `--module-source`, and the legacy `run --native` path (use
`zincar build` and execute the artifact). On Windows the script executes in
the driver process like the installed Windows JIT runner, so fatal script
faults terminate that invocation with the mapped exit code.

`zincar run <file.zcr> -- [args...]` is **single-file temporary script execution**:

- It compiles the file in memory through the existing frontend/IR and the native host
  backend, executes it in an independent child process, and propagates its stdout/stderr,
  exit code and Ctrl-C behavior.
- The toolchain creates or updates no compiler cache, temporary file, or executable. It does not
  touch `.build/` or the working directory at runtime.
- The script itself is not sandboxed: it may read and write files the user points it at.
- On macOS, Linux and Windows, single-file run enables the native optimizer by
  default. Early function-level dead-code elimination removes unreachable
  standard-library code before optimization and assembly, so short scripts pay
  little compile-time overhead while compute-heavy scripts avoid unoptimized code
  generation. `--no-opt` disables the optimization passes for debugging or
  unoptimized baselines; `--opt` remains accepted explicitly. `--safe` and
  `--stack=NMiB|compiler` are accepted as compiler flags.
- By default every invocation is stateless: there is no tiering JIT, warm worker, runtime
  cache, or disk artifact, and `run` does not touch `.build/` or the working directory.
  The explicit opt-in `--cache` mode below is the only exception and writes only under
  the selected cache directory. No warm compiler daemon is part of `zincar run`.
- There is no LLVM path and no shebang handling in this command.

### Opt-in repeat-run cache

On Linux x86-64 and Apple Silicon macOS, the standalone native driver supports
`zincar run --cache [--cache-dir=DIR] FILE -- ARGS...` for repeated runs of the
same script. Without `--cache`, the cache is never read or created.

- **Location and permissions:** `--cache-dir=DIR`, else `ZINCAR_CACHE_DIR`, else
  `$XDG_CACHE_HOME/zincar/run` (or `$HOME/.cache/zincar/run` on Linux and
  `$HOME/Library/Caches/zincar/run` on macOS). Newly created directories are
  private (`0700`) and entries/locks are `0600`, owned by the current user and
  never executable. Directories that are group/world writable or not owned by the
  user are rejected, and cache use falls back to an in-memory compile. The cache
  is safe to delete at any time (`rm -rf` the directory); entries are not evicted
  automatically, and changing source/arguments produces new content keys.
- **Content-addressed entries:** the key hashes the running driver executable
  (toolchain identity), the canonical safety/optimization/stack/target/standard-root options,
  the normalized source path and the main source bytes. Program arguments after
  `--` are not part
  of the key, so different argument lists reuse the same compiled image. Each entry
  stores the compiler's consumed-source receipt (all local `include` files, with
  SHA-256 digests), the process working directory, and the executable image with
  its own SHA-256. Embedded standard-library sources are covered by the toolchain
  hash instead of filesystem reads.
- **Validation and corruption handling:** every hit re-checks the execution image
  hash and platform ELF/Mach-O layout, the receipt digest, and the current SHA-256
  of every consumed local source file (including included files). Any mismatch,
  unreadable file, truncated/corrupt header or byte change is a miss: the driver
  recompiles in memory, atomically replaces the entry, and executes the fresh image.
- **Publication and concurrency:** misses take an advisory exclusive `flock` on a
  per-key lock file, re-check the entry, compile, write the complete entry to a
  private temporary file in the cache directory and atomically `rename` it into
  place. Other writers either wait and hit the published entry or publish an
  identical generation; temporary files are removed on all failure paths.
- **Safety scope:** the cache stores native code derived from your Zincar source and
  executes it only after the validations above; it is not a sandbox, and the script
  still has the user's normal filesystem access when it runs. `--cache` requires
  the standalone native driver (not the legacy `run --native` path). The debug
  `--stdlib-root` override is supported and participates in the key; every
  filesystem standard-library source it reads is also covered by the receipt. Set
  `ZINCAR_CACHE_DEBUG=1` to print `run cache hit`/`miss` diagnostics on stderr.

A bare `zincar run` (no file) is reserved for a future **project mode**. It is not implemented in
this stage and is rejected rather than guessing from `zincar.pkg` or `src/main.zcr`. Project
scripts remain available through the explicit legacy path below.

## Migration from the old native `run`

The old `zincar run file.zcr` built a native executable with `mkexe` and executed it. That
behavior is now an explicit compatibility path:

```sh
zincar run --native file.zcr -- args          # old build-and-run behavior, uses .build/run cache
zincar build file.zcr -o app && ./app args    # explicit two-step legacy native flow
```

Use `--native` or `build` when you need:

- stack-guard tests (`zincar run --native --stack-guard file.zcr -- args`);
- project manifest invocation (`zincar run --native -- args` inside a `zincar.pkg` tree);
- cross-target native execution (`--native --target=...`);
- the old `.build/run/*.mkexe` cache semantics.

On Windows, `run --native` uses a temporary executable rather than the POSIX
`.build/run` cache. The default Windows path maps the Zincar PE image into
memory and never falls back to an executable file.

The old development-only switches `--jit`, `--no-write` and `prepare-jit` are removed: single-file
`run` always uses the installed JIT and always writes no toolchain files.

## Installation layout and tool lookup

`python3 tools/bootstrap.py --install` is the only place that builds and publishes JIT tools and
the standalone native driver. On macOS arm64 it installs alongside the compiler and assembler
under the checkout-local install directory `.build/`:

```text
.build/
  zincar1.aarch64
  zincar-as.aarch64
  jitc.macos-aarch64
  jit_runner.macos-aarch64
  jit-tools.json
  zincar-native
  native-driver.json
```

`jit-tools.json` records the target, a content hash of all source/protocol inputs that determine
the tools, and the size/SHA-256 of both binaries. `native-driver.json` records the standalone
driver target, a content hash of its compiler/assembler/stdlib/host inputs, and the size/SHA-256
of `zincar-native`; it is written when Clang is available to build the driver. The launcher reads
these installed files from the installation directory relative to itself, validates the manifest
versions and binary hashes, and never builds, repairs, or writes them at script execution time.
`bin/zincar` dispatches supported `run`/`build`/`check` commands to a valid `zincar-native`;
otherwise it continues to the Python JIT or source path, which validates the installed JIT files
independently. It works with read-only checkout, working-directory and cache permissions. The
whole installed tree can be moved to a new path; keep the checkout sources and installed tools
together because validation reads those sources. A stripped binary-only distribution is not
implemented.

If the platform is unsupported, the tools are missing, a binary is corrupt, or the launcher and
installed tools come from different source versions, the Python JIT path exits with a clear error
and the command to reinstall (`python3 tools/bootstrap.py --install`). No write or fallback occurs.
For native dispatch specifically, an absent/stale/unsupported native driver falls back to that
source path; a corrupt native manifest or binary fails closed with the same reinstall command.
Set `ZINCAR_NO_NATIVE_DISPATCH=1` to force the source path.

## Intel macOS implementation

The ordinary source installer compiles the native runner with Clang and
publishes `.build/jit_runner.macos-x86_64` with a manifest tying it to
`zincar1.macos` and `zincar-as.macos`. The regular compiler emits
position-independent Intel Mach-O assembly, the assembler consumes stdin,
and the runner receives the resulting standalone image over a private pipe.
No host linker, image file or startup preparation step is used for scripts.

The runner accepts only the bundled compiler/assembler image layout, not
arbitrary Mach-O files or dynamically linked scripts. It starts anonymous
pages read-write, then makes the code region read-execute; writable script
globals remain on separate non-executable pages. Normal program arguments,
environment, stdin, stdout and stderr are retained. Missing or incompatible
installed tools are rejected without repairs or fallback. The Intel path
inherits the current standalone Intel backend's capabilities (ordinary
`f64`/`f32` and C ABI are not enabled by JIT); `--stack=auto`, `--stack-guard`
and LLVM are not accepted by the Intel script path.

The installed acceptance checks the public command on native Intel macOS,
including first-use sandbox write denial. An explicit Rosetta run is a
local smoke test only and does not satisfy that native gate.

## Linux x86-64 implementation

The POSIX `bin/zincar` is still a Python driver. On Linux, the source
installer publishes the native pair, compatibility manifest, and (with Clang)
the standalone single-binary driver and its manifest:

```text
.build/
  zincar1
  zincar-as
  jit-linux-tools.json
  zincar-native
  native-driver.json
```

A valid installed standalone driver is dispatched by default; the driver below is the
fallback and recovery path. The driver checks the installed manifest and hashes before running either
tool. The compiler streams native ELF assembly into anonymous memory and
the installed assembler reads stdin to make an ELF image in a separate
anonymous `memfd`. The driver checks the ELF layout, seals the image against
modification, and executes it by file descriptor in a child process. It
does not write an ELF file to disk, invoke clang or install another tool on
first use. This is in-memory native compilation, not a hot-code tiering
engine. For this source-launcher path the installed checkout, Python, tools and
source/manifest metadata remain part of the distribution. The standalone
native single-binary driver on Linux x86-64 removes that runtime dependency for
`build`, `check` and `run`; see
[native distribution prerequisites](native-distribution-plan.md). Measured
single-file run costs for the installed launcher, standalone driver, Node.js and
Bun on Linux x86-64 are in the [single-file JIT benchmark](../bench/jit.md).

The Linux host must permit executable `memfd` and descriptor execution.
When policy prohibits these, the launcher reports the error and suggests
explicit `run --native`, which can write build artifacts. There is no
automatic disk fallback. The kernel write-denial sandbox is an acceptance
fixture, not a restriction imposed on user scripts: normal programs remain
free to perform their requested file I/O.

## Linux AArch64 cross-installed tools

Linux AArch64 uses the same anonymous, sealed ELF execution as x86-64, but
its native compiler, assembler and explicit-build driver come from a
version-matched **cross-built package**. Native frozen-seed replay,
`tools/bootstrap.py --install`, and the source-based full suite are not
implemented on Linux AArch64.

For a trusted package, build from an exact checkout on a supported build
host, transfer the directory, then stage it on Linux AArch64 from the same
checkout (which must not already have a `.build` directory):

```sh
# On the supported cross-build host:
python3 -I -B tests/linux_aarch64_cross.py package /path/to/zincar-arm64
# On the matching target checkout on Linux AArch64:
python3 -I -B tools/jit_linux.py --install-cross /path/to/zincar-arm64
./bin/zincar run ./script.zcr -- arg
```

The package's manifest ties the ARM64 native binaries to the compiler,
assembler, and launcher inputs, and installation rejects differing hashes
or wrong ELF architectures. A manifest is not a signature; obtain the
package from a trusted builder. It does not make arbitrary script code
sandboxed. LLVM and stack guards are not enabled by Linux ARM64 JIT.
`run --native` remains an explicit disk-writing alternative using the
installed `mkexe`.

The scoped Linux AArch64 pilot transfers tools built on Linux x86-64 to a
native Linux AArch64 runner in the same run, then runs the public installed
JIT acceptance under OS filesystem write denial. It does not rely on
QEMU or claim native source bootstrap.

## Inventory of changed test/tool call sites

The existing native-run tests and gates now select the legacy path explicitly:

- `tests/build.zcr` manifest/argument/error run cases use `zincar run --native`.
- `tools/stack_gate.py` and `tools/guard_gate.py` use `zincar run --native` for stack-guard
  execution.
- `docs/quickstart.md` and `docs/external-projects.md` use `--native` where the old project
  or Linux workflow is described.
- `tests/jit.py` stages a fresh checkout, runs `tools/bootstrap.py --install`, and accepts the
  installed default `zincar run ./script.zcr -- args` under read-only directories and a
  write-denying macOS sandbox, without any preparation/warm-up step.
- `tests/jit_linux.py` exercises native Linux source installs and proves actual
  kernel filesystem write denial using Landlock or bubblewrap. The shared CI
  install phase calls it with the already installed root. The expanded standalone
  fixture also checks relocated install, missing tools, default `bin/zincar`
  dispatch with source tools hidden, native manifest validation/fallback, and the
  opt-in run cache including corruption recovery, concurrent writers and the
  no-write default.
- `tests/jit_windows.py` runs the shared argv and binary I/O contract against
  the native runner and verifies the public installed CMD driver, access
  violation handling, and unchanged source/install and working trees.
  This checks snapshots and an unusable temp location, not an OS deny-write
  sandbox.
