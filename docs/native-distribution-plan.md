# Native release prerequisites

This is a design note, not another installer. The [current source install](quickstart.md)
is not a single-binary distribution and makes no changes to the user's PATH.

| Platform | What is installed today |
| --- | --- |
| Linux x86-64 and macOS | `tools/bootstrap.py --install` provisions checkout-local compiler/assembler tools under `.build/` and the supported JIT tools/receipt. `bin/zincar` is a Python launcher that locates its checkout and libraries. An intact checkout's real `bin` directory may be placed on PATH; copying or symlinking just the launcher elsewhere is not relocation. Apple Silicon source installation also uses Clang for its JIT helper. |
| Windows x64 | Source installation uses native Python and the documented Clang/lld/SDK toolchain, then publishes a local tool generation. `bin/zincar.cmd` locates the compiler, assembler, JIT helper and `lib` relative to the batch file or current checkout-local generation. Adding an intact checkout's `bin` to PATH is not the same as copying the batch file into a bin directory. |
| Experimental targets | Cross-emission or a test runner does not count as a native, installed release. Only claim a release on hosts with an actual build-and-run acceptance test. |

**First deliverable: a native AOT-only release proof on Linux x86-64.**
Use one host-native Zincar command to dispatch `build` to callable current
compiler and assembler entry points. Do not shell out to the Python
launcher or to separate compiler/assembler files. Give the compiler a
read-only embedded provider for `std:` imports, preserving ordinary
filesystem resolution for application modules. Keep the tested source
bootstrap and existing source launcher intact. This is smaller and easier
to verify than attempting to replace bootstrap, CI and JIT packaging in
one change.

Release proof: copy only the candidate executable into a clean user bin
directory. Invoke it by name on PATH from a different empty working
directory, with no checkout, installed helper binaries, Python or Clang
in PATH. Compile and execute both a trivial program and one using
`std:io` plus a local source module. Exit status/stdout must match the
existing native driver; the only files created must be explicitly
requested outputs. Examine OS dependencies; ordinary platform libraries
are fine, but a required separately installed launcher or resource
bundle means the one-file proof has not passed.

After that proof, add the existing isolated JIT execution behind the same
image. Preserve child-process crash/interrupt handling and platform
executable-memory protections, e.g. by having the native executable
re-enter an internal runner mode. Do not unpack a helper to disk on a
default script run. Opt-in LLVM can still require an external Clang,
documented separately. A complete one-file distribution also needs real
Windows/macOS executable acceptance and packaging/signing appropriate to
each host. A Python freezer, a zip containing multiple tools, or a
startup extractor does not satisfy the proof above.
