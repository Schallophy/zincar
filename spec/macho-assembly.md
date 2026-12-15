# Shared macOS ARM64 assembly (pilot)

`bin/zincar emit-macho-asm program.zcr --target=macos-aarch64 > program.s`
exposes the native backend's existing Apple-compatible ARM64 assembly. For
this target, native `zincar build` and `zincar run` assemble the same source
with the bundled assembler and need no Apple toolchain at runtime. The
frozen CAS bootstrap, Intel macOS, and Windows routes are unchanged.

```sh
zincar-as program.s --target=macos-aarch64 > program-native
chmod +x program-native
xcrun clang -arch arm64 -c program.s -o program.o
xcrun clang -arch arm64 -nostartfiles -Wl,-e,_start program.o -o program-system
codesign --verify program-native
codesign --verify program-system
```

The source uses the normal Darwin ARM64 entry-point ABI and page-relative
addressing. The external route keeps Apple's defaults for PIE and signing.
The native route uses the existing Mach-O writer and ad-hoc signature. This
is the subset emitted by Zincar, not a general replacement for Apple's
assembler or linker.

To compose a program with a second unit in this subset, use
`zincar-as program.s --target=macos-aarch64 --source=support.s`. The pair must
fit the existing aggregate assembly input limit. Every symbol must have a
unique definition; unresolved and duplicate labels are errors. For the
external route, assemble each source into its own object and pass both
objects to the linker. This composes sources, not object files, on the
Zincar route and does not add language-level FFI or dynamic linking.
