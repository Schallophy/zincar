# Shared Linux x86-64 assembly (pilot)

`bin/zincar emit-elf-asm example.zcr --target=linux-x86_64 > example.s`
uses the live native instruction emitter, with LLVM/GNU Intel assembly spelling.
The same file goes into either toolchain:

```sh
zincar-as example.s --target=linux-x86_64 > example-native
chmod +x example-native
clang --target=x86_64-unknown-linux-gnu -c example.s -o example.o
ld -static -e _start example.o -o example-external
```

This is a shared subset, not an implementation of all GNU assembler syntax.
The compiler emits a standalone non-PIE program with its own entry point; it
does not need libc. Global declarations, `.text`, `.data`, destination
widths and explicit absolute symbol immediates use interoperable spellings.
Linux x86-64 `zincar build` and `zincar run` use this shared assembly with
bundled `zincar-as`; they do not invoke Clang or the system linker. The
low-level compiler default and the source-only bootstrap still use CAS.
The historical inputs and the macOS/Windows build routes are unchanged.

For testing independent references, `zincar-as main.s --source=support.s`
accepts one additional Linux x86-64 source. The primary must place `_start`
at the beginning of text. The native route composes the sources in one
symbol namespace, not ELF object files. Define each label once across both
files; duplicate and unresolved labels are rejected. The external route can
assemble each input separately, then resolve their relocations with the
system linker. This does not add Zincar-language foreign declarations, C
runtime linking, shared libraries, or general ELF object reading.
