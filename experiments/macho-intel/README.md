# Dual-entry Intel Mach-O experiment

This directory supplies an opt-in assembly proof and compiler experiment. The
default application path and historical seed/anchor inputs do not change.
The bundled assembler starts at the first text instruction (`_start`) using
LC_UNIXTHREAD. Apple ld explicitly starts at `_zincar_dyld_start` via LC_MAIN.
Those entries share one body after normalizing the arguments: the dyld shim
copies argc, argv and envp pointers into fixed scratch space, bounded to 64
arguments and 127 non-null environment entries. It does not assume that
memory before dyld's argv is writable. The limits are for this experiment,
not proposed user-program limits. Failure exits distinguish startup shape
(9), argv (10), environment (11), and shim input limits (1).

```sh
src=experiments/macho-intel/dual-entry.s
zincar-as "$src" --target=macos-x86_64 > native
chmod +x native
xcrun clang -arch x86_64 -c "$src" -o system.o
xcrun otool -rv system.o
xcrun clang -arch x86_64 -nostartfiles -Wl,-e,_zincar_dyld_start system.o -o system
codesign --force -s - system
codesign --verify native
codesign --verify system
env -i ZINCAR_POC=Y ./native A
env -i ZINCAR_POC=Y ./system A
```

Check each image independently for output `ABI\n` and status 42. Confirm the
system binary retained PIE/LC_MAIN with `otool -hv` and `otool -l`; the native
binary still uses the bundled signed LC_UNIXTHREAD writer. Apple's object
should have a PC-relative data relocation. This does not add relocatable
object support to Zincar.

## Compiler-generated opt-in assembly

Build current tools first (for example with the repository's test driver).
The compiler option is orthogonal to the application driver: the normal
`zincar build/run` paths and the frozen seed remain unchanged.

```sh
.build/test/zincar1 --target=macos-x86_64 --emit=macho-intel-asm \
  tests/fixtures/macho-intel/argv.zcr > argv.s
python3 -I -B tests/macho_intel_gate.py .build/test/zincar1 .build/test/zincar-as
```

For the generated files, link independently with Apple clang and
`-nostartfiles -Wl,-e,_zincar_dyld_start`. Zincar-as uses the first text
instruction via LC_UNIXTHREAD. The optional `--rosetta-smoke` gate exercises
both paths on Apple Silicon without counting it as native Intel validation.

The generated startup shim copies only the pointer vectors into a separate
mapping, rather than allocating on dyld's stack or guessing adjacent writable
memory. It reads argc as a C int and keeps the old application-facing
`[argc, argv..., NULL, envp..., NULL]` layout; the strings are still borrowed.
The shared pointer-count budget is 1,048,576 entries (the XNU desktop
[argument byte limit](https://github.com/apple-oss-distributions/xnu/blob/main/bsd/sys/syslimits.h)
is 1 MiB and even an empty argument takes a terminator). The shim checks the
vector bounds and allocation before proceeding. It neither copies the apple
vector nor changes the standalone handwritten proof above.

The gate runs identical startup cases on both images, around the old 64/127
limits and above them. For its generated relocation case it splits one
compiler-emitted assembly unit at a function boundary and adds only section
and symbol visibility directives. The two separate Apple objects carry the
real compiler-generated call and callee, and Apple ld resolves their branch
relocation. Both final binaries must run the same generated code. This is
not separately compiling two Zincar modules or a general hosted C ABI.
The bundled `--source` is static assembly composition, not an object linker.

Linux CI cross-compiles the fixtures, checks the bundled Intel executable
metadata and reads Clang's Mach-O branch relocation; it cannot run the
binaries or check Apple linking. macOS ARM64 CI also runs the gate when
Rosetta is already available, without installing it. To run the Linux check:

```sh
python3 -I -B tests/macho_intel_gate.py .build/test/zincar1 .build/test/zincar-as \
  --cross-assembly-only --cross-clang clang
```

Only opt-in output is covered: the option rejects `--stack-guard` rather
than emitting its absolute references. Real Intel macOS execution, expanded
coverage and self-hosting still gate any default change.
