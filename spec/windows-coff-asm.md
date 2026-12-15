# Windows x86-64 shared assembly pilot

The live native compiler can emit Intel COFF assembler text:

```text
zincar1 examples/hello.zcr --target=windows-x86_64 --stack=3MiB --emit=coff-asm > hello.s
zincar-as hello.s --target=windows-x86_64 > native.exe
clang --target=x86_64-pc-windows-msvc -c hello.s -o hello.obj
lld-link /entry:_start /subsystem:console /nodefaultlib /stack:3145728,65536 /out:external.exe hello.obj kernel32.lib
```

Use a command shell with binary-safe native stdout redirection, such as
`cmd.exe`, and the Windows SDK x64 library directory on the linker search
path (or pass the full path to the import library). Features using
`CommandLineToArgvW` also need `shell32.lib`.

Both paths consume the same Intel-syntax file; the external path uses an
ordinary relocatable COFF object and resolves `__imp_*` via import libraries.
The native path uses `# zincar .stack` and `# zincar .import` metadata to build
the direct PE without SDK dependencies. Clang ignores those comments; specify
the matching stack reserve and commit to the external linker. The emitted
examples still use the Zincar startup and Win64 calling convention. This is
not arbitrary COFF input, arbitrary FFI, a general object linker, or a Windows
unwind metadata guarantee. The default Windows CAS path and frozen seed
sources remain unchanged.

The native Windows CI installs the compiler from source and compares internal
and external outcomes for pure arithmetic and real Win32 stdout. It checks
stack metadata, a missing-library failure, and legacy versus shared native PE
equality. LLVM and the SDK are only needed for the interoperability check and
external example, not for default builds or source-only cold bootstrap.
