# Windows ARM64 cross-compilation with Zincar

On an existing supported compiler host:

```sh
zincar build app.zcr --target=windows-aarch64 -o app.exe
zincar emit-coff-asm app.zcr --target=windows-aarch64 > app.s
```

The first command builds a classic ARM64 PE32+ console executable. The live
Zincar compiler parses and checks the source, optimizes its IR when requested,
and lowers it to ARM64 COFF assembly. LLVM clang assembles that text and
lld-link packages the PE. The assembler/linker are resolved from PATH or
`ZINCAR_WINDOWS_ARM64_CLANG` / `ZINCAR_WINDOWS_ARM64_LLD`; no target SDK, CRT
or bundled import binaries are required. Assembly-only output requires neither
external tool. This target is separate from the native seed bootstrap formats.

The target supports integer-call ABI including stack arguments, guarded stack
growth (using Windows stack probes, not Zincar's separate `--stack-guard`),
unwind information, UTF-8 `std.args`, binary inherited stdio, read/write/open
and close, file create/truncate and OS append, virtual allocation/free, and
bounded sleep. File mode bits do not specify Windows ACLs; files use Windows'
normal security inheritance. Process/mapping and file helpers map only a
subset of Windows errors to platform-neutral errno values. Unsupported
primitives, including process orchestration, platform-specific directory
iteration and clocks, fail at compile time. `--safe` checks ordinary code;
Optimization runs by default (`--no-opt` disables it; `--opt` remains accepted) without ARM64 register allocation on this target until
callee-save unwind metadata is supported.

This does not install an ARM64 Windows-hosted compiler, support a Windows
ARM64 frozen self-host chain, add an LLVM IR or C ABI backend, or run scripts via
JIT. It uses the default 32 MiB executable stack reserve and rejects stack
overrides. The pilot cross-builds regular and optimized programs on a supported
host and runs both generated artifacts on native Windows ARM64; inspecting the
PE on a cross-build host alone is not a runtime pass.
