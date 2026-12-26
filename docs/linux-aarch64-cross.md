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

The standalone acceptance builds the fixture and compiler/assembler/mkexe
package with the latest Zincar code, writes the JIT manifest, then executes and
installs those exact artifacts on real Linux AArch64. Cross output inspection
alone is not the native acceptance. The canonical recipe is the native
`linux-aarch64-cross-pilot.yml` workflow:

```sh
# On the Linux x86-64 build host
sh tools/bootstrap.sh --install
./bin/zincar build tests/fixtures/linux-aarch64-cross.zcr \
  --target=linux-aarch64 --safe --opt -o "$package/opt"
# Build zincar1, zincar-as, mkexe for linux-aarch64, then write the manifest:
sh tools/write-linux-jit-manifest.sh "$PWD" "$package" linux-aarch64
```

Transfer the package to a native Linux AArch64 host, run `opt` and `plain`
with the fixture arguments, then install it with
`sh tools/install-linux-aarch64.sh --install-cross "$package"`.
