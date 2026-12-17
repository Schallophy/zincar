# Experimental Windows ARM64 portable run kit

The kit is separate from the ordinary Zincar source installer and public
`bin/zincar.cmd`. It does **not** install a Windows ARM64-hosted Zincar
compiler, add ARM64 self-bootstrap, or change default `run` dispatch.

In a staged kit on Windows ARM64, with the native LLVM Clang executable on
PATH (or an absolute `ZINCAR_WINDOWS_ARM64_CLANG` override):

```cmd
path\to\kit\bin\zincar.cmd run example.zcr --safe -- "argument with spaces"
```

The kit contains the real Zincar source compiler built for Windows x64
(running under Windows ARM x64 emulation), a classic ARM64 runner, the
Zincar libraries and the ARM64 assembly runtime. **Script machine code and
the runner are native ARM64; the compiler process is not.** Clang
assembles compiler output over a pipe. The runner's C linker accepts the
limited ARM64 COFF relocations emitted by the formal Zincar AOT backend,
resolves the runtime's allowlisted DLL imports, registers the ARM64 unwind
table and maps code RX / data RW. Python, lld-link, and on-disk assembly,
object, executable and cache outputs are not involved in the run path.
Toolchain provisioning occurs before running scripts; script-explicit
file I/O is still allowed. There is no fallback to a temp executable,
Python compiler, native disk mode, or an alternate backend. Only
`run [--safe] [--opt] file.zcr -- [args...]` is exposed by the kit.

Verification commands:

```console
python -I -B tests/jit_windows_arm64.py
python -I -B tests/jit_windows_arm64_portable.py cross-build /tmp/zincar1-x64.exe
```

The first checks deterministic PE production and rejection behavior from
actual live-compiler output, including assembly/link operations under a
macOS write-denial sandbox. The second verifies the compiler
artifact's x64 PE machine.

The optional hosted `windows-11-arm` pilot is the end-to-end gate. It
reconstructs the existing x64 source ladder using ARM64 Python and x64
emulation, with no downloaded or uploaded Zincar binaries. In the same job
it builds a native runner with Clang and the Windows SDK, stages an
independent portable kit, and calls the relocated CMD command with that x64
Zincar compiler and ARM64 Clang. It checks original binary stdin/stdout, checked
and optimized compilation, accepted and rejected options, no-write in
ACL-protected kit/work directories with no usable TEMP, fault and build
errors, and explicit user file I/O and Unicode argv. Optional timings show
the elapsed x64 compilation, clang tail, and in-memory link separately;
this does not measure a future native ARM64 compiler.

The pilot derives no host guarantee from cross-compilation alone. The
ARM64 compiler host chain, clang-free source execution, a release-grade
portable package, and broader ARM64 target support remain separate work.
