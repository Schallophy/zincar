# System primitives for a native driver

> Status: **stat, getdents and getcwd landed; a monotonic clock primitive landed as `sys_monotonic_ns`** (2026-12).
> The wall-clock probe workaround is no longer needed for monotonic timeouts; `spec/v0.md §3.11`
> is the current closed table, and `stat`, `getdents`, `getcwd`, `create`, `lock_open` and
> `monotonic_ns` are the names whose lowering differs per target.
> This file records what the host actually does with the four calls a Zincar `bin/zincar` would
> need.
> Every number below was measured on macOS 26.5 arm64 with raw syscalls, not copied from a header.

## Why these four

Historically `bin/zincar` was Python because a Zincar program could not yet do
what the driver does every run; the POSIX entry is now a shell/native-tool
launcher, while these are the host primitives that launcher and driver need:

| Need | Linux | macOS | What the driver uses it for |
|---|---|---|---|
| recover the working directory | `getcwd` 79 | no syscall | resolve relative paths |
| file metadata (mtime, size, type) | `stat` 4 | `stat64` 338 | cache invalidation, "is it a file" |
| list a directory | `getdents64` 217 | `getdirentries64` 344 | find `*.zcr`, test discovery |
| wall clock | `gettimeofday` 96 | `gettimeofday` 116 | timestamps in logs |

## What the host does (macOS 26.5 arm64, Darwin 26)

Probes: `svc #0x80` with `x16 = n` (arm64), `syscall` with `rax = n` (x86-64 under Rosetta);
the buffer is either the OS-provided stack, a `MAP_ANON` mapping (what the compiler's stack and
heap are), or a `__DATA` global, as noted.

| Call | Number | Result |
|---|---|---|
| `__getcwd(buf, size)` | 326 | **gone.** `svc` kills the process with `SIGSYS`, arm64 and x86-64 alike; macOS 26.5's `sys/syscall.h` has no `SYS_getcwd`. `libc`'s `getcwd()` still returns the path, but the only working raw route found is `open(".", O_RDONLY)` + `fcntl(fd, F_GETPATH = 50)`. |
| `fcntl(fd, F_GETPATH, buf)` | 92 | works, including into `MAP_ANON` memory. This is the route `getcwd` would have to take on macOS. |
| `gettimeofday(tv, tz)` | 116 | writes a correct 16-byte `timeval` **and still returns `EFAULT` (`-14`)** when `tv` is in `MAP_ANON` memory. With a `__DATA` global or the OS-provided stack the same call returns 0. libc's `gettimeofday()` returns 0. A program that ignores the return value sees working time; one that checks it sees failure. |
| `stat64(path, buf)` | 338 | returns 0, including into `MAP_ANON` memory. Raw struct is 144 bytes: `st_mode` u16 at +4, `st_mtimespec` i64/i64 at +48/+56, `st_size` i64 at +96. |
| `getdirentries64(fd, buf, n, basep)` | 344 | exists; `basep` must point at a writable 8-byte slot. Passing 0 is `EFAULT`, not "ignore the offset". |

Linux numbers in the table above are from the relevant headers; this session could not run them
on a Linux host. They are listed so the two targets stay visible, not as verified facts.

## Why this is not a table edit

The current model is **one IR syscall instruction = one kernel syscall with the target's number**
(`sys_num` in both backends). Three of the four break that:

1. **`getcwd` on macOS is not a syscall any more.** It is `open` + `fcntl(F_GETPATH)` + `close`,
   and `F_GETPATH` always writes up to `PATH_MAX` (1024) bytes regardless of the size argument.
   The language contract either requires a 1024-byte buffer on macOS or needs a scratch buffer
   and a copy loop.
2. **`gettimeofday` cannot write into the memory a Zincar program owns.** The compiler's stack
   and heap are anonymous mappings; the call reports `EFAULT` there. It would need a
   target-owned `__DATA` scratch and a copy to the caller, or a different clock source.
   The build cache does not actually need a wall clock — mtimes are enough — so the clock is
   the least urgent of the four.
3. **`stat` writes a target-shaped struct.** Darwin and Linux disagree on every offset
   (mode 4 vs 24, size 96 vs 48, mtime 48 vs 88). The IR has to promise a *normalized* record
   (mode / size / mtime sec / mtime nsec) and the backend has to copy the target fields out.

The raw-syscall model also has a second cost: the frozen Python compiler (`cc/back/*.py`) emits
a bare `syscall` for every `sys_*` name. A normalized primitive cannot be expressed there without
teaching the frozen side the per-target layout too, which is exactly the duplication the project
removed by freezing it.

## Vocabulary check

`stat` normalizes with instructions both assemblers already encode (verified in
`compiler/as_arm64.zcr` and `compiler/as.zcr`):

- arm64: `sub sp, sp, #160`, `ldrh wN, [sp, #4]`, `ldur xN, [sp, #96]`, `stur`, `add sp, sp, #160`.
- x86-64: `sub rsp, 160`, `movzx rax, word [rsi+4]`, `mov rax, [rsi+96]`, `mov [r8+8], rax`.

`getcwd` does not: it needs either a conditional branch (`b.cond` on arm64, which the assembler
does not encode — it has `cbnz`, `b`, `bl`; `as_arm64.zcr` also has `cmp` only register/register)
or `csel` to turn a successful `fcntl` into the buffer address. Extending that vocabulary is safe
for the bootstrap as long as the *compiler's own sources* never emit the new forms: the seed
assembler (`asm0`/`seed/`) only assembles the compiler, and the compiler would emit the forms
only for programs that call `getcwd`.

## The choice

**A. Raw syscall plus backend composite.** Keep the IR name = syscall model, let each backend
emit the sequence, and update both the Zincar *and* Python tables. Cheap in the IR, expensive in
the frozen side and in the "one name = one syscall" invariant.

**B. A primitive instruction in the IR.** Add an IR kind (e.g. `prim stat`) with normalized
semantics, implemented by the reference interpreter and lowered per target by the backends. The
Python frontend never emits it, so the frozen compiler stays out of the loop. The whitelist test
then separates *raw syscalls* (closed set, unchanged) from *primitives* (typed, normalized).
This is the design the project's own rule points at: platform differences belong in the
backend/syscall layer, and the language layer must not expose a target-shaped struct.

## Slice plan (route B)

1. **Done: `sys_stat(path, out32)`.** 32-byte normalized record. arm64: `stat64` into a 160-byte
   stack scratch, then `ldrh/ldur/stur`; x86-64: `stat`/`stat64`, `movzx`/`mov`. No branches and
   no vocabulary change. Interpreter: `os.stat`, writing sec/nsec. Wrappers live in `lib/stat.zcr`
   (`st_mode`, `st_size`, `st_mtime`, `st_nsec`, `is_dir`, `is_file`); `tests/stat.zcr` runs a
   regular file, a directory, a missing path and the `--safe` facade.
   The route landed as **a normalized name in the closed table**, not as a new IR instruction:
   the IR already carries a name and the whitelist test owns the set, so one name + per-target
   copy is less surface than a new kind. The **frozen Python backend (`cc/back`) does not
   implement the normalization**; it is not a referee for `stat` (the interpreter is). Its number
   tables stay out of the whitelist check on purpose.
2. **Done: `sys_getcwd(buf, size)`.** Linux is the kernel call; macOS 26 removed `__getcwd`, so the
   lowering is `open(".")` + `fcntl(F_GETPATH)` + `close` on both mac targets. No new assembler
   vocabulary was needed: `cmp` + `cset` + `cbnz` (arm64) and `cmp` + `jl`/`je` (x86) express the
   checks, and both assemblers already had those. The buffer rule is uniform — at least 1024 bytes
   (`PATH_MAX`) and not null — so Linux, macOS and the interpreter agree; `lib/cwd.zcr` wraps the
   raw call and returns the path length, `tests/cwd.zcr` covers the raw call, the facade and a
   `--safe` caller.
3. **Done: directory listing.** `getdirentries64` / `getdents64` are rewritten in place into the
   packed `[namelen][type][name][NUL]` stream; both backends emit a one-per-module helper that
   performs the loop (the first lowering with a loop). `lib/dir.zcr` is the handle API;
   `tests/dir.zcr` covers the raw stream, the handle and the `--safe` caller. Darwin's offset
   argument needs a writable slot; Linux does not.
4. **Done: the writable side.** `sys_create(path, mode)` is the twentieth name: Linux's `creat` takes
   `(path, mode)` directly, Darwin has no `creat` syscall so it is `open(path, 0x601, mode)`. It is
   create-or-truncate and write-only, so the build's two needs (artifacts and data files) are the
   same primitive at different modes; `lib/file.zcr` is the facade (`fl_put`, `fl_put_str`,
   `FILE_READ`, `FILE_RUN`), `tests/file.zcr` covers it, and `sys_open` keeps its three
   non-creating flags so reading still cannot create anything.
5. **Done: rename and whole-file reads.** `sys_rename(from, to)` is the twenty-first name and the
   first one that needs no per-target work: Linux 82 and Darwin 128 take the same two arguments.
   `fl_get` closes the read side of `lib/file.zcr` with one rule worth stating — a file that does
   not fit the caller's slice is `-34` (ERANGE), never a silently truncated read, because a
   driver that parses a source file must not read half of it.
6. **Done: the native build driver.** `tools/mkexe.zcr` is what these primitives were for:
   `mkexe <compiler> <assembler> <target> <src> <out>` compares a content fingerprint and
   newest mtime of the include closure with the artifact's stamp, captures compiler output
   through a pipe into memory, forwards the assembled input through stdin while capturing the
   image in memory, and only after both stages succeed writes `<out>` and its receipt-gated
   stamp directly. A normal build creates **no temporary files** beside the output: the
   compiler's consumed-source receipt travels through a second pipe using
   `--source-receipt-fd=N` (an inherited descriptor, mutually exclusive with the existing
   `--source-receipt=PATH` file form). Compile and assemble failures, malformed/empty images,
   and invalid receipts happen before publication, so the previous executable and stamp stay
   intact. The direct publish unlinks and recreates `<out>` after the whole chain succeeds
   (fresh-inode replacement on macOS) instead of staging a temporary file and renaming it; a
   publish-stage write failure removes the partial file, and concurrent writers to the same
   output path are not serialized. `-o -` writes the image to stdout with no files at all.
   Staleness covers the whole **include closure**: the driver scans `include "..."` the way
   `compiler/loader.zcr` does (comments stripped first, the keyword at the start of a stripped
   line, a string is not a comment, `$RT` = `rt/zcr.zcr` from the current directory) and hashes
   every file read. It is a **second implementation** of that rule — tools must not depend
   on `compiler/` — so `tests/mkexe.zcr` pins it from both sides: any included file rebuilds, a
   commented-out or quoted include does not, and a mutual cycle is rejected by the compiler while
   the scan itself terminates. Two disclosed limits: paths are keyed by spelling (no `..`
   normalization), and the closure is capped at 64 files; both degrade to "rebuild every time",
   never to a wrong "up to date".
   Deliberately not there yet: rebuilding the toolchain itself — that is still `bin/zincar`'s job.
   `tests/mkexe.zcr` builds the driver with the toolchain and checks the first build,
   stdout builds, concurrent outputs, the up-to-date run, rebuilds, and failed/malformed builds
   with no temporary files left behind.
7. Clock last, if at all: a `__DATA` scratch is proven to work, but the cache only needs mtimes.