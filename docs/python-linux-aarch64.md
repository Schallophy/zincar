# Linux AArch64 (Python reference backend)

`zincarc`, Zincar's Python reference compiler, can build the same small
language subset it already accepts on the other reference targets:

```sh
./zincarc examples/hello.zcr --target=linux-aarch64 -o hello
./hello # run on a 64-bit AArch64 Linux host
```

On 64-bit AArch64 Linux the target is auto-selected. Other hosts may
cross-compile with the explicit target. This needs Python 3.9+, but does
not need Clang, GNU `as`/`ld`, libc, a dynamic loader or a target sysroot.
The executable uses the Linux AArch64 kernel ABI and has separate
read/execute code and read/write data segments. The language-level
integer calling convention uses eight register arguments, with the
rest on a 16-byte aligned stack. The legacy `main(heap, sp)` receives a
zero-filled 64 KiB allocation and the original argc/argv stack pointer.

This is a reference-compiler target, not a full self-hosted compiler
port, new JIT, or implementation of modern `--safe` or standard-library
features in the frozen Python frontend. The frontend still exposes the
same `sys_read`, `sys_write`, `sys_open`, `sys_close` and `sys_exit`
primitives; failures use negative Linux errno. Its low-level
`get*`/`put*` operations are raw memory accesses, not a bounds-checked
slice API. Existing frozen seed inputs retain their original targets.

To check real native execution on AArch64 Linux, run:

```sh
python3 -I -B tests/python_linux_aarch64.py
```

The test checks native target autodetection, read/write permissions
inside ELF, stack arguments and recursion, heap and local memory,
binary stdin/stdout, Unicode and empty arguments, a relative Unicode
filename, negative errno, stderr, and the process exit code.
`--inspect-only` checks cross output without claiming native execution.
