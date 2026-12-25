# Platform contract (v0)

This page is not the language spec. The language spec is `v0.md`; what is written here are **the facts the
implementation has to report to the kernel/loader**, which do not belong to zincar but to the target platform.

There is only one reason this page exists: every piece of platform knowledge is one more thing to copy by hand when the
platform changes. Write them down as a table first, so the code can gradually move towards the table; otherwise the constants scatter into two copies.

---

## 1. The eight dimensions (linux-x86_64)

| # | Dimension | Value | Where it lives today |
|---|---|---|---|
| 1 | Object file format | ELF64, a single `PT_LOAD`, R+X, no dynamic linking | `emit_elf` in `compiler/as.zcr`, `link` in `asm0/zincaras.py` |
| 2 | Machine type | `EM_X86_64` = 62 | `compiler/as.zcr:1197`, `asm0/zincaras.py` |
| 3 | Load base | `0x400000` | `ASM_BASE` / `BASE` |
| 4 | Entry point | base + 120 (ELF header 64 + one program header 56) | `ASM_HDR` / `HDR`, written into `e_entry` |
| 5 | Syscall numbers | read 0 · write 1 · open 2 · close 3 · mmap 9 · exit 60 | `SYS_NUM` / `sys_num_of`; `_start` goes through `mmap_num` / `exit_num` |
| 6 | Argument registers | `rdi rsi rdx r10 r8 r9`; the number goes in `rax` | `SYS_ARGS` / `sysreg` |
| 7 | Page size | not depended on explicitly: 32 MiB default (override in whole MiB), the kernel rounds to pages | mmap size emitted into `_start` |
| 8 | Stack | the entry point mmaps the app reserve (32 MiB by default) itself, `rsp` points at the end | `_start`; the kernel default of 8 MiB is not enough |

The current Win64 compiler writes one `.stack N` CAS directive (reserve in MiB); the
native assembler writes it to `SizeOfStackReserve`. The bytecode-independent directive
does not change the entry instructions or `SizeOfStackCommit`. The Windows assembler
retains the compiler reserve for legacy CAS without the directive so historical anchor
output still produces the same headers. The frozen Python reference does not interpret
this directive.

On POSIX the private stack mmap does not have a guard page. Exceeding the chosen
reserve is unsupported, not a guaranteed trap: a process might fault or write
into a neighboring mapping. Native tooling that needs the larger compiler
budget opts in explicitly at build time.

Row 5 used to be "the same thing written in two places": once in the `sys_num` table and once hardcoded when
`_start` emitted mmap/exit. The second target forced that to be cleaned up — `_start` does not go through the
IR and has no instruction to look up, but what it wants is **a number**, and `mmap_num` / `exit_num` supply a
number per target, which is enough. Changing platform now touches this one place.

## 2. The three things that are not the platform's

| Thing | Belongs to |
|---|---|
| Integer semantics (i64, truncating division, arithmetic right shift, explicit unsigned 64-bit ops) | `spec/v0.md §3 and §4` |
| IR text format | `spec/v0.md §8` |
| Capacity limits | `compiler/limits.zcr` (`tools/capcheck.zcr` guards them) |

The criterion: **does it change when the platform changes.** What changes is the platform; the language does not.

## 3. The boundaries of `--target`

There are four values today. After the second target appeared, `--target` went from "validated only" to **really
being passed down**: the backend's syscall numbers / mmap flag bits / error normalization and the packaging all branch on it.
`windows-x86_64` is the first **partial** target: it supports native compiler and assembler execution but not the full POSIX syscall surface (see §4.7).

**The default is decided by the entry point**:

| Entry point | When `--target` is not given |
|---|---|
| `bin/zincar` / `zincarc` (user entry point) | probes the host: Linux/x86_64 → `linux-x86_64`, Darwin/arm64 → `macos-aarch64`, Darwin/x86_64 → `macos-x86_64`; if the probe fails it is a usage error and an explicit target is required |
| `zincar1` / `zincar-as` / `zincar-backend` / `asm0` (low-level tools) | `linux-x86_64` (the deterministic baseline of the self-hosting chain; internally the target is always passed explicitly) |

The POSIX build entry does not probe Windows: request Windows output explicitly.
`tools/bootstrap.py` detects native Windows x64 for `--cold` and `--install`.
The native Windows batch driver selects PE explicitly.

Explicit values:

| Case | Behavior |
|---|---|
| `--target=linux-x86_64` | ELF; the default of the low-level tools |
| `--target=macos-x86_64` | Mach-O; both implementations are byte-for-byte identical |
| `--target=macos-aarch64` | dynamic Mach-O; both backends are byte-for-byte identical |
| `--target=windows-x86_64` | PE32+; host compiler emits Win64, the native `zincar-as` writes the image; `asm0/pe.py` is the frozen reference with a fixed 16 MiB stack reserve |
| Any other value | usage error, exit 2; both implementations reject it the same way and the diagnostics are byte-for-byte identical |
| Used together with `--emit=ir` | the target does not affect the IR: the IR is platform-neutral, only the legality of the option is checked |

The diagnostic is fixed:

```
Unknown --target=<value>(optional linux-x86_64 / macos-x86_64 / macos-aarch64 / windows-x86_64)
```

## 4. The eight dimensions of macos-x86_64

The second table, parallel to linux-x86_64. **Only the first five rows and the eighth differ** — the
machine type and the argument registers are the same x86-64 SysV set.

| # | Dimension | Value | Difference from linux |
|---|---|---|---|
| 1 | Object file format | Mach-O 64: `LC_SEGMENT_64` × 3 (`__PAGEZERO` + `__TEXT` R+X + `__LINKEDIT` r) + `LC_UNIXTHREAD` + `LC_CODE_SIGNATURE`, no dynamic linking | ELF header + `PT_LOAD` → Mach-O header + load commands |
| 2 | Machine type | `CPU_TYPE_X86_64` = `0x01000007` | `EM_X86_64` = 62 |
| 3 | Load base | `0x100000000` | `0x400000` |
| 4 | Entry point | `rip` = `0x1000001c0` inside `LC_UNIXTHREAD` (`x86_THREAD_STATE64`, flavor 4 / count 42) (**absolute** address) | `e_entry` is also an **absolute** virtual address; **`LC_MAIN` cannot be used** |
| 5 | Syscall numbers | BSD-style prefix `0x2000000` + number: read 3 · write 4 · open 5 · close 6 · exit 1 · mmap `0xC5` | bare numbers 0/1/2/3/60/9 |
| 6 | Argument registers | `rdi rsi rdx r10 r8 r9`; the number goes in `rax` | **identical** |
| 7 | Page size | `0x1000`: `vmsize` must be rounded to pages, `filesize` need not be; **the signature's `codeLimit` must be page-aligned** | not depended on explicitly |
| 8 | Stack | the entry point mmaps the app reserve (32 MiB by default) itself; **`MAP_ANON` is `0x1000`**, not Linux's `0x20`; 4 KiB are left at the top of the stack for Rosetta's syscall return path | `MAP_ANONYMOUS` = `0x20`; 16-byte alignment at the top of the stack is enough |

Row 8 is **the one most easily copied wrong**: Linux's `MAP_PRIVATE|MAP_ANONYMOUS` is `0x22`, macOS's
`MAP_PRIVATE|MAP_ANON` is `0x1002`. Moving `0x22` to macOS means `0x20` lands on `MAP_RESERVED0080` (a
historical flag that was never implemented), and the anonymous mapping does not hold.

### 4.2 Why the entry point is `LC_UNIXTHREAD` and not `LC_MAIN`

`LC_MAIN` looks like "the modern way", but it does not work in this file — XNU's `load_main()`
sets `result->needs_dynlinker = TRUE` **unconditionally**:

```c
static load_return_t
load_main(struct entry_point_command *epc, ...)
{
	result->using_lcmain = TRUE;
	result->needs_dynlinker = TRUE;      /* ← unconditional */
	...
```

After the command loop, `if (result->needs_dynlinker && !dlp) ret = LOAD_FAILURE;`
→ `load_return_to_errno` maps `LOAD_FAILURE → EBADEXEC` → `kern_exec.c`
`goto badtoolate` → `psignal_with_reason(current_proc(), SIGKILL, ...)`.
The kernel comment puts it bluntly: `kernel does *not* use entryoff from LC_MAIN. Dyld uses it.`
— the process does not run a single instruction; measured, it is just `Killed: 9`.

`LC_UNIXTHREAD` bypasses dyld: `load_unixthread` calls `load_threadstack`
(`rsp == 0` → use `VM_USRSTACK64`) → `load_threadentry` (reads `rip` directly) →
`load_threadstate`, and sets `result->unixproc = TRUE`. Afterwards `exec_copyout_strings` +
`thread_setuserstack` in `kern_exec.c` put argc/argv on the stack and overwrite
rsp — so the backend's `mov r12, rsp` in `_start` sees the same layout on both platforms.

Three fields need no value: `cs` (`set_thread_state64` forces `USER64_CS` when
`full == FALSE`), `fs`/`gs` (copied as-is, 0 is fine) and `rflags` (the kernel normalizes
it with `(ts->rflags & ~EFL_USER_CLEAR) | EFL_USER_SET`). `slide` is non-zero only under
`MH_PIE` or with dyld, flags = 0 so it is always 0, and `rip` can be written as an absolute address.

**`__PAGEZERO` is not optional.** On macOS 27 the AppleSystemPolicy rejects an x86-64 executable that lacks
it: the process is killed before it runs a single instruction. It must cover from address 0 up to the load base
(`vmaddr=0`, `vmsize=0x100000000`) and must not map any file bytes.

### 4.3 Signatures: a hard gate on Apple Silicon

```c
/* mach_loader.c */
if (!got_code_signatures && cs_process_global_enforcement()) {
	ret = LOAD_FAILURE;
}
```

On Apple Silicon `cs_process_global_enforcement()` is true — **without `LC_CODE_SIGNATURE`
it is `LOAD_FAILURE`**, regardless of arm64 / x86-64 (x86-64 artifacts running under Rosetta
have to be signed as well). As soon as the self-hosting chain has to call `codesign` it is no
longer self-hosting, so the SHA-256 is written by hand in `compiler/as.zcr`.

Rosetta on macOS 27 relaxes this check for unsigned x86-64 files (measured: they do start), but the signature is
kept anyway: it is part of the format contract, and it keeps older Apple Silicon systems accepting the artifacts.
What really changed is that the signature **must be valid**: `codeLimit` page-aligned, flags and CodeDirectory
fields correct, otherwise CoreTrust rejects it before AppleSystemPolicy does.

Structure (**entirely big-endian** — ld64 has `#define bl htonl`, and not a single field of the
signature is little-endian):

```
__LINKEDIT:
  CS_SuperBlob      magic 0xfade0cc0 · length · count=1 · {type 0, offset 20}
  CS_CodeDirectory  magic 0xfade0c02 · version 0x20400 · flags 0x20002
                    (CS_ADHOC | CS_LINKER_SIGNED)
                    hashOffset 96 · identOffset 88 · nSpecialSlots 0
                    nCodeSlots = codeLimit / 4096 · codeLimit
                    hashSize 32 · hashType 2(SHA-256) · pageSize 12
                    execSegBase / execSegLimit / execSegFlags
                    "zincar\0" + zero padding to 96
                    nCodeSlots × 32-byte page hashes
```

`codeLimit` must be **aligned to 4 KiB pages** (the start of `__LINKEDIT` follows the same alignment).
CoreTrust on macOS 27 rejects a signature that is 16-byte aligned but not page-aligned — the symptom is that
the process gets `SIGKILL` and the log says `Unrecoverable CT signature issue`. With page alignment every page
hash is a fixed 4096 bytes, so the "hash only the actual bytes of the last page" special case is gone. The hard
conditions in the kernel's `cs_validate_codedirectory`:
`length >= sizeof(*cd)` (**108**, i.e. the full struct, not the 88 that matches the version),
`pageSize` must be 12 or `PAGE_SHIFT`, `hashSize == hashtype->cs_size`,
`hashOffset / hashSize >= nSpecialSlots`, `(length - hashOffset) / hashSize
>= nCodeSlots`, and `ident` must be NUL-terminated.

### 4.4 Error convention: macOS uses CF plus a positive errno

The two platforms report syscall errors in completely different ways:

| | Linux | macOS |
|---|---|---|
| Success | `rax` = the return value, CF ignored | same |
| **Failure** | `rax` = **-4095..-1** (a negative errno) | `rax` = **a positive errno**, **CF = 1** |

Spec §3.11 says "failure is negative", and `zcr_readfile` in `rt/zcr.zcr` decides on `fd < 0` /
`n < 0`. Without handling it, a failing `open` on macOS returns +2 (ENOENT), which is taken as
`fd=2` and read from — not an error, but a **silently wrong result**.

So under the macOS target, six instructions are inserted after every syscall that multiply rax by `(1 - 2·CF)`:
multiplied by 1 on success it returns unchanged, multiplied by -1 on failure it becomes -errno.

```
setb cl           ; CF → cl (cannot use al: rax is the return value, an 8-bit write clobbers the low 8 bits)
movzx rcx, cl
add rcx, rcx      ; rcx = 0 or 2
sub rcx, 1        ; rcx = -1 or 1
neg rcx           ; rcx = 1 or -1
imul rax, rcx     ; success: the original value; failure: -errno
```

**Decide by CF, not by the value of errno** — even if macOS one day makes errno 64 bits, the semantics do not
change; guessing from the size of errno is wrong whenever errno happens to equal a legitimate return value.

Nothing is inserted after `exit`: it does not return, so those six instructions would never run.

### 4.5 `sys_open` takes three arguments on macOS

`sys_open` has only two arguments (creation is `sys_create`, see spec §3.11), while macOS's `open` is
`open(path, flags, mode)` — the kernel reads `rdx` as the mode. zincar's `sys_open` never creates a file, so the
mode is never used, but the register must not hold a dirty value (the consequences depend on the kernel: it may
just be ignored, or it may be EACCES). So under the macOS target `rdx` is set to 0 when emitting.

The Linux side does not need this: the kernel does not read the third argument when the flags lack `O_CREAT`.
`sys_create` is the other side of the same fact: it has a mode argument, macOS keeps it in `rdx` (`0x601` in the
flags slot), and Linux passes it to `creat` in `rsi` — no dummy register anywhere.

### 4.6 macos-aarch64: native arm64 is a dynamic target

A static `LC_UNIXTHREAD` artifact for native arm64 is killed outright by the AppleSystemPolicy
on macOS 27 (`Killed: 9`; clang's `-static` artifacts behave the same way). So this target has
to use a **dynamic Mach-O**: `LC_MAIN` + `LC_LOAD_DYLINKER` + `LC_LOAD_DYLIB(libSystem)`.
The code itself still only uses five syscalls; libSystem is nothing but dyld's entry ticket.

| # | Dimension | Value | Difference from macos-x86_64 |
|---|---|---|---|
| 1 | Object file format | Mach-O 64 **dynamic**: `LC_SEGMENT_64` × 3 + `LC_MAIN` + `LC_LOAD_DYLINKER` + `LC_LOAD_DYLIB` + empty dyld metadata + `LC_CODE_SIGNATURE` | static `LC_UNIXTHREAD` → dynamic `LC_MAIN`/dyld |
| 2 | Machine type | `CPU_TYPE_ARM64` = `0x0100000C`, subtype 0 | `CPU_TYPE_X86_64` |
| 3 | Load base | `0x100000000` | identical |
| 4 | Entry point | `LC_MAIN.entryoff` = header length; dyld puts `argc` in `x0`, `argv` in `x1`; `_start` passes `x1 - 8` to `zcr_argc` | x86 uses the absolute `rip` of `LC_UNIXTHREAD` |
| 5 | Syscall numbers | `x16` = the **bare** BSD number (no `0x2000000` prefix): read 3 · write 4 · open 5 · close 6 · exit 1 · mmap 197; `svc #0x80` | x86 uses `0x2000000 | n` |
| 6 | Argument registers | `x0..x7`; from the 9th on, the stack; the return value is `x0` | x86 uses `rdi rsi rdx r10 r8 r9`, 6 of them |
| 7 | Page size | **`0x4000` (16 KiB)**: the segment `vmsize/filesize` are rounded to 16 KiB; the signature has `pageSize = 14`, `codeLimit` = the signature dataoff (which includes the dyld metadata) | x86 is 4 KiB / `pageSize=12` |
| 8 | Stack | the entry point mmaps the app reserve (32 MiB by default); `MAP_ANON = 0x1000`; `sp` is 16-byte aligned | identical, except the entry point gets argv from registers |

The signature is still ad-hoc + `CS_LINKER_SIGNED`, with `execSegBase=0` and `execSegLimit` = the size of the
`__TEXT` segment. `codeLimit` reaches up to the start of the signature, so the dyld metadata is covered by the
page hash as well; that differs from the x86 static target, where `codeLimit = __TEXT filesize`.

Arm64 targets the macOS 15.0 deployment ABI. No imports does **not** mean a
zero-filled chained-fixups header: [dyld validates the import format and segment
count](https://github.com/apple-oss-distributions/dyld/blob/dyld-1286.10/mach_o/ChainedFixups.cpp#L183-L226)
even for an empty table. The 56-byte payload uses `DYLD_CHAINED_IMPORT` (1),
starts at offset 32 with one zero entry per segment (3, or 4 with `__DATA`),
and empty imports and symbols at offset 52. An 8-byte empty export trie follows.
All 64 bytes are covered by the ad-hoc signature. See [bootstrap §6.1](bootstrap.md)
for rebuilding the historical snapshots on this host.

**Implementation status**: both backends (`cc/back/aarch64.py` and `compiler/backend_arm64.zcr`) are done and their
artifacts are byte-for-byte identical; the AArch64 encoders in `asm0/arm64asm.py` and `compiler/as.zcr` can also
write native arm64 dynamic Mach-O, byte for byte identically. After the cold start, zincar1 → zincar2 → zincar3
only uses zincar's own tools, no Python and no clang anymore.

## 4.7 windows-x86_64: PE32+, Win64 ABI and native tools

Both the compiler and assembler can be built and verified on Windows itself.
A clean checkout needs native x64 Python and the frozen source seed, not a
downloaded Zincar binary or a Windows SDK.

### 4.7.1 Reproduce the source-to-Windows chain

From a fresh Windows x64 checkout (CI uses Python 3.12):

```bat
python -I -B tools/bootstrap.py --cold
```

This stages only source inputs, bootstraps the text seed and frozen source
anchors using a limited ABI bridge, then runs the current native tools and
`tests/windows-native.cmd`. It compares compiler and assembler generations and
runs fresh hello and payload-enum programs from the final compiler. No outputs are installed.

To keep a usable pair in the checkout, run the following **instead** in
Command Prompt. The install rebuilds from the same isolated text inputs and
requires the same tests and byte comparisons, even if a cache already exists:

```bat
python -I -B tools/bootstrap.py --install
bin\zincar.cmd build examples\hello.zcr --raw -o "local hello.exe"
"local hello.exe"
```

Only the final unbridged pair is published to
`.build/windows-x86_64/<generation>/{zincar1.exe,zincar-as.exe}`.
The generation is the lowercase hex SHA-256 of the concatenated raw SHA-256
digests of the compiler, then the assembler. After checking both files, the
installer replaces the single `current` file atomically on the same volume.
The batch driver reads this name once per build. A failed check or a locked
pointer leaves the previous selection in place. Old and unselected directories
may remain: remove unused ones only when no build or install is running.
Re-run `--install` to refresh the tools. No PATH or machine settings change.

Alternatively, to build a standalone Windows kit from a fresh Linux or macOS checkout:

```sh
bin/zincar rebootstrap
bin/zincar test windows
sh tools/prepare-windows.sh ../zincar-kit
```

The bootstrap reconstructs the current compiler and assembler from the
native source root on the supported POSIX host. The kit uses the normal
`bin/zincar build --target=windows-x86_64` path, checks every PE with a disposable host-native Zincar checker, and carries the
current sources alongside the Windows executables. To check an individual
artifact with an installed launcher, use
`zincar run tools/pecheck.zcr -- FILE.exe`. This inspects structure only; the
separate Wine integration test still uses its independent reference. Transfer the kit **without newline
conversion** to a new writable folder. In that folder in Windows Command Prompt:

```bat
tests\windows-native.cmd
bin\zincar.cmd build examples/hello.zcr --raw -o greeting.exe
greeting.exe
```

The native test checks binary streams and exit codes, six-argument calls, a 20 MiB
frame, environment, arguments, file operations and an unsupported call. It rebuilds
the compiler and assembler on Windows, compares both to the cross-built programs
byte for byte when using a cross-built kit, rebuilds a third compiler with the second pair, and runs a fresh
hello, enum example and directory fixture from that compiler. **Use a fresh kit
for each run**; the test creates files and directories. The directory probe
covers UTF-8, short reads, multiple OS pages, concurrent handles, EOF, missing
paths and final-component junctions. On filesystems without junction support
that last case is reported as skipped locally; hosted Windows CI requires it.
A skipped Wine check in the POSIX suite is not a Windows execution result.

The batch driver accepts `build file.zcr [-o file.exe] [--no-opt] [--safe]` only
(optimization is on by default; `--opt` remains accepted).
Use forward slashes in include paths. The batch driver normalizes input filenames. Run from the root containing
`rt/`, because the loader resolves `$RT` there. For lower-level use **in the standalone kit** in cmd.exe:

```bat
bin\zincar1.exe examples/hello.zcr --target=windows-x86_64 >hello.cas
bin\zincar-as.exe hello.cas --target=windows-x86_64 >hello.exe
```

The target is explicit even on Windows: these low-level tools default to Linux.
Use cmd.exe rather than a shell that decodes and re-encodes native stdout.

### 4.7.2 Image and ABI

| # | Dimension | Value | Difference from linux-x86_64 |
|---|---|---|---|
| 1 | Object file format | PE32+ with RX `.text`, RW `.rdata` (data + imports) and DIR64 `.reloc` for absolute addresses | ELF64 with `PT_LOAD` |
| 2 | Machine type | `IMAGE_FILE_MACHINE_AMD64` = `0x8664` | `EM_X86_64` = 62 |
| 3 | Load base | `0x140000000`, relocatable when absolute addresses are present | `0x400000` |
| 4 | Entry point | `_start` at RVA 0x1000; calls main, then ExitProcess | The kernel supplies argv directly |
| 5 | Syscalls | Static imports from KERNEL32 and, for argv, SHELL32; no CRT | Direct kernel calls |
| 6 | Argument registers | RCX, RDX, R8, R9 then stack; 16-byte alignment and 32-byte shadow space; fifth argument at RBP+48 | SysV uses six registers, no shadow space |
| 7 | Page size | Section alignment 4096, file alignment 512 | No explicit dependency |
| 8 | Stack | 32 MiB default (or the explicit reserve); loader commits 64 KiB and grows through guard pages | `_start` maps its own stack |

The frozen Python reference and native assembler differ only in the stack
reserve field on the hello fixture. Before moving RSP down by a page or
more, a private probe touches every crossed page without destroying
argument registers. There is no SEH unwind metadata or general C FFI.

`_start` passes a zeroed 64 KiB context when requested. For `main(hp, sp)`
  it snapshots `GetCommandLineW` via `SHELL32!CommandLineToArgvW` and
  `GetEnvironmentStringsW`, converts to UTF-8, and supplies
  `[argc, argv..., NULL, envp..., NULL]`. Additional arguments are zero.
  Startup allocation or conversion failure exits 127.

### 4.7.3 Runtime boundary

- Static KERNEL32 imports handle `read`, `write`, `open`, `close`, `exit`,
  `getpid`, `create`, `rename`, `unlink`, `mkdir`, `chdir`, `stat`, `getdents`,
  `lock_open`, `monotonic_ns`, and the trusted pair `mem_alloc` / `mem_free` (anonymous VirtualAlloc/VirtualFree).
  `lock_open` opens/creates the file with `CreateFileW(OPEN_ALWAYS)` (read/write/delete sharing,
  non-inheritable handle), takes a one-byte `LockFileEx` exclusive non-blocking lock and returns
  0 with the handle, 1 for `ERROR_LOCK_VIOLATION` (busy), or a negative errno on failure;
  `LockFileEx` is imported only when the module uses `lock_open`.
  `monotonic_ns` calls `QueryPerformanceCounter`/`QueryPerformanceFrequency` and scales
  the counter to nanoseconds with quotient/remainder; a failed or zero-frequency query
  returns `-EIO`. Those two imports are emitted only when the module uses `monotonic_ns`.
  `open_append` uses `CreateFileW(OPEN_ALWAYS)` with `FILE_APPEND_DATA` (read/write/delete
  sharing, non-inheritable handle), so every `WriteFile` on the handle appends at the current
  end without `SetFilePointer`; the existing `CreateFileW` import covers it. The IR interpreter
  uses the same `CreateFileW` access/creation modes and wraps the handle with
  `msvcrt.open_osfhandle` in binary mode without CRT `_O_APPEND`, preserving binary bytes and
  the existing fd close lifecycle; Win32 failures map to negative errno values.
  Handles 0/1/2 refer to the standard streams; closing those is a no-op.
  Other file descriptors are native HANDLEs. I/O is byte-oriented, with
  no automatic newline or console code-page conversion.
- Paths are UTF-8, converted to UTF-16 before calling Win32. Normal Windows
  path restrictions apply. Open accepts 0/1/2 for read/write/read-write on an
  existing file. Create truncates. Rename replaces a destination file on the
  same volume. Creation inherits Windows ACLs; the POSIX mode argument is not
  applied. Stat reports synthetic regular/directory modes, 64-bit byte size
  and Unix mtime (seconds plus nanoseconds at Windows' 100 ns precision).
- Windows x64 `open_dir` uses [CreateFileW](https://learn.microsoft.com/en-us/windows/win32/api/fileapi/nf-fileapi-createfilew)
  with `FILE_FLAG_BACKUP_SEMANTICS | FILE_FLAG_OPEN_REPARSE_POINT` and
  validates the opened handle using `FileAttributeTagInfo`. It closes and
  rejects a final reparse point (`-40`) or regular file (`-20`). This does
  not prevent Windows from resolving reparse points in intermediate components.
  Ordinary file opens always keep their normal following behavior; referencing
  directory operations no longer changes File reads. Native enumeration uses
  `FileIdBothDirectoryInfo` on the same handle. Directory enumeration in the
  Windows IR interpreter is explicitly unavailable (`-38`), not emulated by
  reopening a path.
- A 4 KiB page per active directory holds a cursor and OS records until
  `close`. Reads emit only complete packed UTF-8 entries; `-22` if no entry
  fits, `-36` if the UTF-8 name exceeds 255 bytes, `-84` for invalid UTF-16.
  These do not consume the pending entry. After the last page, EOF is sticky.
- Errors use negative errno values for missing paths, denied access,
  invalid handles, invalid flags/counts and existing paths. Other system
  errors return -5. A broken input pipe reads as EOF.
- POSIX process calls (`fork`, `execve`, `wait4`, `pipe`, `dup2`), `chmod`,
  `access` and `getcwd` remain unsupported and are rejected before
  emission. The POSIX test runner and the Windows LLVM target are not provided;
  native Windows source-only bootstrap and checkout-local installation are supported.

## 5. What adding a platform entails (the order cannot be reversed)

1. **Numbers and registers** (rows 5 and 6) — first make the artifacts emit the correct syscalls;
2. **Object file packaging** (rows 1–4) — then let the kernel recognize the file;
3. **Entry point and pages** (rows 7 and 8) — finally make it run reliably: how the stack is
   obtained, and whether the mmap length has to be aligned to the target page size.

Doing it the other way round (writing the file format first, thinking about the syscalls later) yields artifacts
that `file` recognizes and that crash on the first run, and it is impossible to see which layer the crash is in.

The criteria of this page are split in two: `tests/target.sh` guards the target abstraction (the default and the
explicit value give the same artifact, an unknown target is rejected the same way, the IR is target-independent);
`tests/macho.sh` guards the packaging (both sides byte-for-byte identical, `file` recognizes it, `lief` field by field).

### 5.1 Why a green `tests/macho.sh` does not mean "it runs on a Mac"

The Linux kernel does not understand Mach-O, so this suite **cannot execute the artifacts**. What it can pin down is:

| What it can pin down | What it cannot |
|---|---|
| The structure is correct (magic, segment names, fileoff, vmsize page alignment, rip, initprot) | whether the kernel accepts this file |
| The signature structure and the page hashes (compared against hashlib independently) | whether the kernel accepts this signature |
| Both implementations are byte-for-byte identical | whether the syscalls really go through |
| The default artifact has not changed by a single byte | how the stack and mmap behave on a real kernel |

The last mile has to be verified on a Mac (see [`MAC.md`](../MAC.md)): `file` confirms the
format, `./prog; echo $?` is compared against the interpreter.

### Compiler source paths on Windows

The installed Windows launcher supplies the process working directory to the
compiler. Drive and UNC share roots stay rooted, and either slash spelling
is accepted. A root-relative operand uses the current drive or share when
the working directory is configured. A drive-relative operand such as
`C:example.zcr` is rejected rather than guessed. Device and extended-length
prefixes such as `\\?\` are not supported by the source resolver.

The loader expands and keys module edges, cycle detection and consumed-source
receipts by the same resolved lexical path. With a working directory, a
relative path and its equivalent absolute path have one key. Diagnostics
use normalized slashes and can print paths below that directory relative to
it. The Windows build cache resolves the entry path exactly as the loader
does before it validates a cached receipt.

Resolution is lexical, not file-ID based. As on POSIX, dot segments are
processed before opening a file: a segment followed by `..` is interpreted
lexically even if that segment denotes a symlink or reparse point. Apart from
a Windows drive letter, case is preserved. Hard links, symlink targets,
8.3 aliases and case variants are not coalesced. POSIX host paths keep case
and literal backslashes even when generating a Windows binary.

Direct low-level `zincar1.exe` callers can pass
`--source-cwd=<absolute Windows directory>` to resolve relative and absolute
names together. It must match the process working directory, not an arbitrary
import root: paths under this directory may be opened relative to the process.
Supply it when invoking by bare executable name, because
the raw process argument need not contain the executable's physical path.
The public `zincar` launcher supplies it automatically.
