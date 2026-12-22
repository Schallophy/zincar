# Hosted startup prototype

For native macOS arm64 assembly and Linux x86-64 ELF assembly, the direct
compiler option `--c-entry` emits a platform CRT entry point (`main`), and
the public launcher exposes it as `bin/zincar emit-c-abi --c-entry` (native
Linux x86-64/macOS arm64 only). The source must export
`export "C" fn hosted_entry() i32` with no parameters.
Compile and link the emitted assembly using the platform C driver; no C
translation unit needs to be written. Normal library-mode output remains
unable to access startup arguments or the hosted environment.

The generated entry captures the CRT's original argc, argv and envp before
tail-calling the Zincar entry function. `std.args` uses its existing checked
interfaces. The experimental `lib/host_env.zcr` helper copies a value to
caller-owned writable storage, returning its byte length (including zero for
a present empty value), `-2` for missing, `-22` for an empty key or a key
containing NUL or equals, or `-34` for insufficient storage. Failures leave
storage unchanged. Copying is byte-oriented; it does not append a NUL.

No safe interface returns the raw environment pointer. The internal
`__zcr_hosted_envp()` builtin requires both the generated entry mode and an
explicit unsafe context in checked code. It is not a portable process API.
With the original CRT environment kept intact, an unsafe exec operation may
pass this original pointer table through unchanged. This is not a snapshot
of a mutable foreign runtime environment: foreign code must not change the
table or its strings while this API or inheritance path is in use. Behavior
after setenv, unsetenv or a special embedding CRT is not specified.

Run the actual linked application smoke with
`python3 -I -B tests/hosted_startup.py .build/test/zincar1` on a supported
host. The test compiles linked fixtures in ordinary and optimized mode and
spawns a fresh image with the original environment using an explicit
absolute executable path; it does not invoke a shell.

This prototype uses the public `emit-c-abi --c-entry` option on native Linux
x86-64 and macOS arm64. Windows, macOS Intel, ARM Linux, LLVM-hosted and
embedded C library entry points are not in its scope.
