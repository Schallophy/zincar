# Windows ARM64 Python compiler target (pilot)

Run the Python reference compiler on a program in the seed dialect:

```powershell
python zincarc script.zcr --target=windows-aarch64 -o script.exe
.\script.exe
```

On a native Windows ARM64 Python host the target is inferred. `--emit=asm`
writes complete AArch64 COFF assembly including the Win32 entry and runtime;
`--emit=ir` remains target-neutral. Emitting assembly or IR requires only
Python. Emitting a runnable PE32+ also needs LLVM `clang` and `lld-link` on
PATH, or the full executable paths in `ZINCAR_WINDOWS_ARM64_CLANG` and
`ZINCAR_WINDOWS_ARM64_LLD`. These are assembler/linker dependencies, not the
Zincar LLVM IR backend. No target SDK, CRT or checked-in import libraries
are required. Existing targets do not pick up these requirements.

The output uses classic ARM64 (not ARM64EC), integer arguments in
x0–x7 with excess arguments on the stack, guarded stack growth and unwind
records. It implements the seed entry conventions: zero parameters,
a legacy 64 KiB zeroed scratch pointer, or scratch plus the UTF-8 argv
block. Standard streams use Win32 byte I/O. Files opened for read, write
or both must already exist; paths are UTF-8 and converted to UTF-16. Direct
console text interpretation, long-path policy and remaining OS errors
remain subject to Windows; only a subset of Win32 errors map to errno and
other failures return `-EIO`.

This is **not** the normal self-hosted `zincar` compiler, JIT, modern
standard library, or proof of a Windows ARM64 self-host bootstrap. No CRT
startup, environment block, new syscall families, C ABI or floating-point
ABI is added. The tests cross-build on hosts with clang/lld, and
`python -I -B tests/python_windows_arm64.py --native` additionally requires
an actual Windows ARM64 Python process and ARM64 clang/lld binaries. That
mode executes native programs and a frozen seed tool. Cross-building alone
does not prove runtime compatibility.
