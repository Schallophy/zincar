# Cross-build executables for Linux AArch64

Run the installed Zincar toolchain on a supported POSIX build host
(Linux x86-64 or macOS arm64) and select the destination explicitly:

```sh
zincar build examples/hello.zcr --raw --target=linux-aarch64 -o hello
# Copy hello to a 64-bit Linux AArch64 machine and run ./hello there.
```

This uses Zincar's current frontend, AArch64 backend and native assembler.
It produces a freestanding ELF64 executable, with no system linker, target
sysroot, dynamic loader, LLVM or emulation. The current frontend retains
`--safe`; optimization is on by default (`--no-opt` disables it, `--opt` remains
accepted). The image has an NX
stack; generated writable globals have their own non-executable mapping.

To inspect the intermediate assembly, use
`zincar emit-elf-asm <file.zcr> --target=linux-aarch64`. The native assembler
accepts that assembly from a file or from `--stdin` and emits the ELF to
stdout. Both driver and assembler leave existing target formats unchanged.
A cross host will not launch this output for you.

This is AOT cross-compilation, not a Linux ARM64 source installation or
JIT. `--c-abi`, LLVM and `--stack-guard` are not available for this target.
The target implements file/stdio operations, basic process calls, memory
mapping, normalized stat and cwd. Other OS primitives (such as
`getdents`, locks or clocks) return compiler diagnostics rather than
encoding a syscall for the wrong OS.

The standalone acceptance builds with the latest Zincar code, packages
the fixtures and compiler/assembler/mkexe, then runs and exercises those
exact artifacts on real Linux AArch64. Cross output inspection alone is
not the native acceptance:

```sh
# Supported build host, directory must not exist:
python3 -I -B tests/linux_aarch64_cross.py package ./arm64-artifacts
# On a 64-bit Linux AArch64 host with the same source checkout:
python3 -I -B tests/linux_aarch64_cross.py execute ./arm64-artifacts
```
