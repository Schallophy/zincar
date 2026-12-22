# Process primitives: syscall and ABI contract

> Status: **design proposal for the process-primitives milestone, not implemented**.
> Date: 2026-12-14.
> Scope: `fork`, `execve`, `wait4`, `pipe`, `dup2`, `getpid` on the current
> targets. This document is the contract shared by the language spec, IR,
> both native backends, the LLVM backend, the runtime and the tests.

---

## 1. Why this document exists

A syscall is correct only if five layers agree:

1. the language contract (names, arguments, return values, safety),
2. the IR `syscall` instruction and its whitelist,
3. the x86-64 backend encoding,
4. the arm64 backend encoding,
5. the LLVM inline-assembly backend and its target-specific number table.

A mismatch does not fail loudly. It shows up as `fork()` returning the wrong
value in the child, `pipe()` writing a valid fd into the high half of a slot,
`execve()` reading a non-terminated `argv`, or the same program behaving
differently on macOS and Linux.

The existing five syscalls (`read`, `write`, `open`, `close`, `exit`) already
follow the rules below. This milestone extends the same contract to process primitives so
a shell can be written in Zincar.

---

## 2. Current contract (unchanged)

- The IR has one `Syscall` instruction: a name plus at most **six** i64
  arguments. The kernel reads arguments from registers; there is no stack
  argument path for syscalls.
- The whitelist is closed. An unknown name is rejected by the front end and by
  `ir.zcr`, not silently mapped to `exit`.
- All syscalls return `i64`:
  - success: a non-negative result (byte count, fd, pid, 0),
  - failure: `-errno` (for example `-2` for `ENOENT`).
- macOS reports failure through the carry flag; each backend normalizes it to
  `-errno`. Linux already returns `-errno`, so the normalization step is
  omitted.
- Pointer arguments are i64 addresses. The language has no reference type
  that could carry ownership or bounds for a syscall.

This milestone does not change the instruction shape, the six-argument limit, or the
success/failure convention.

---

## 3. New language surface

Low-level functions in `rt/zcr.zcr` (raw, `unsafe`):

```c
fn sys_fork() i64;

// argv/envp point to arrays of i64 addresses terminated by 0.
// Each address points to a NUL-terminated byte string.
fn sys_execve(path: *u8, argv: *i64, envp: *i64) i64;

// status may be 0. rusage may be 0.
fn sys_wait4(pid: i64, status: *i64, options: i64, rusage: *i64) i64;

// fds points to at least 8 writable bytes.
// On success: fds[0] = read end, fds[1] = write end (both low 32 bits).
fn sys_pipe(fds: *i64) i64;

fn sys_dup2(oldfd: i64, newfd: i64) i64;
fn sys_getpid() i64;
```

These are the kernel-facing functions. Higher-level helpers may wrap them:

- `sys_wait_code(raw)` extracts the normal-exit code as `(raw >> 8) & 0xff`.
  Signal decoding is deliberately not part of this milestone.
- A shell helper builds `argv` arrays and opens redirection targets; it does not
  change the syscall contract.

`sys_fork`, `sys_execve`, `sys_wait4` and `sys_dup2` are permanently `unsafe`.
`sys_pipe` and `sys_getpid` can be wrapped in a safe API once the wrapper owns
the buffer and validates flag/value ranges.

---

## 4. Per-target numbers and ABI

All current targets are 64-bit little-endian.

| target | number register | argument registers | trap | error convention |
|---|---|---|---|---|
| `macos-aarch64` | `x16` = BSD number | `x0`..`x5` | `svc #0x80` | carry set -> `-errno` (`cneg`) |
| `macos-x86_64` | `rax` = `0x2000000 + n` | `rdi`, `rsi`, `rdx`, `r10`, `r8`, `r9` | `syscall` | carry set -> `-errno` (`sbb/xor/sub`) |
| `linux-x86_64` | `rax` = `n` | `rdi`, `rsi`, `rdx`, `r10`, `r8`, `r9` | `syscall` | `rax` is already negative errno |

Syscall numbers:

| name | macOS | Linux x86-64 | arguments | result |
|---|---:|---:|---|---|
| `read` | 3 | 0 | fd, buf, n | bytes / -errno |
| `write` | 4 | 1 | fd, buf, n | bytes / -errno |
| `open` | 5 | 2 | path, flags, mode | fd / -errno |
| `close` | 6 | 3 | fd | 0 / -errno |
| `exit` | 1 | 60 | code | does not return |
| `fork` | 2 | 57 | — | 0 in child, pid in parent, -errno |
| `execve` | 59 | 59 | path, argv, envp | only returns on failure |
| `wait4` | 7 | 61 | pid, status, options, rusage | pid / 0 / -errno |
| `pipe` | 42 | 22 | fds | 0 / -errno |
| `dup2` | 90 | 33 | oldfd, newfd | newfd / -errno |
| `getpid` | 20 | 39 | — | pid |

macOS arm64 uses the raw BSD numbers. macOS x86-64 uses the same BSD numbers
with the `0x2000000` prefix. The two macOS targets must not drift apart.

The LLVM backend already emits inline assembly with the same register layout
and clobber sets. New names add numbers to the same table; the constraint
shape (`=r` output, six `r` inputs, clobbered argument registers, `rax`/`x16`,
`cc`, `memory`) does not change.

---

## 5. Memory layouts

### 5.1 `argv` and `envp`

Zincar uses i64 slots, so the kernel's 8-byte pointer array maps directly:

```text
argv -> [ ptr0 ][ ptr1 ][ ... ][ 0 ]
          |       |
          v       v
        "sh\0"  "-c\0"
```

Rules:

- The array is terminated by a zero slot.
- `argv[0]` is the program name by convention. The kernel does not require it,
  but shells and programs expect it.
- Every string is NUL-terminated and must remain alive until `execve` returns.
- `envp` follows the same layout. Passing `0` means an empty environment.
- This milestone passes an empty environment; inheriting the parent environment is
  deferred (see §11).

### 5.2 `pipe`

The kernel writes two 32-bit ints. The caller provides at least 8 writable
bytes:

```text
fds -> [ read_fd : i32 ][ write_fd : i32 ]
```

On a little-endian host, `get64(fds)` produces
`read_fd | (write_fd << 32)`. The runtime helper must mask:

```c
let raw = get64(fds);
let rfd = raw & 0xffffffff;
let wfd = (raw >> 32) & 0xffffffff;
```

Do not store the two fds as two i64 slots and expect the kernel to write 16
bytes; it writes exactly 8.

### 5.3 `wait4` status

`status` is a 32-bit int written by the kernel. The caller provides at least 8
bytes and reads the low 32 bits. The encoding (exit vs signal, core dump,
stopped state) is **platform-specific**. This milestone:

- exposes the raw status from `sys_wait4`;
- defines `sys_wait_code(raw) = (raw >> 8) & 0xff` for a normal exit;
- does not define portable signal macros yet.

Passing `status = 0` is allowed by the kernel; the caller then cannot inspect
the result. Passing `rusage = 0` is allowed.

### 5.4 `open` flags and shell redirection

`open` flag values differ between macOS and Linux. The design keeps per-target
constants in `rt` and never leaks numeric flags into user code:

| flag | macOS | Linux x86-64 |
|---|---:|---:|
| `O_WRONLY` | 1 | 1 |
| `O_CREAT` | 0x200 | 0x40 |
| `O_TRUNC` | 0x400 | 0x200 |
| `O_APPEND` | 0x8 | 0x400 |

Mode `0644` is passed as a literal. The shell uses
`O_WRONLY | O_CREAT | O_TRUNC` for `>`.

---

## 6. Process semantics

### `fork`

- Returns `0` in the child, the child pid in the parent, `-errno` on failure.
- The child inherits memory, file descriptors and the current working
  directory.
- There are no threads, so there is no `pthread_atfork` problem. The child may
  immediately call raw syscalls or `execve`.
- Do not allocate through a host allocator in the child before `execve`; the
  runtime has no locks, but keeping the child minimal is still the rule.

### `execve`

- Replaces the image on success; it does not return.
- On failure it returns `-errno` in the original process.
- `argv` and `envp` follow §5.1. `argv[0]` should be the command name.
- File descriptors without `CLOEXEC` survive. This milestone does not add `pipe2` or
  `F_SETFD`, so the shell closes unused ends explicitly before `execve`.

### `wait4`

- `pid = -1` waits for any child; a positive pid waits for that child.
- `options = 0` blocks; `options = 1` (`WNOHANG`) returns `0` if no child has
  exited.
- `rusage = 0` is allowed.
- A successful wait returns the pid. Reaping is mandatory; the shell must not
  leave zombies.

### `pipe`

- Returns two fds in the 8-byte buffer described in §5.2.
- Both fds are close-on-exec only if the platform/runtime sets it; this milestone does
  not, so the shell closes them around `execve`.
- A read after all write ends are closed returns `0` (EOF).

### `dup2`

- `dup2(oldfd, newfd)` makes `newfd` a copy of `oldfd`; if `newfd` was open it is
  closed first.
- Returns `newfd` on success, `-errno` on failure.
- Used for `<`, `>` and `2>` redirections before `execve`.

### `getpid`

- Returns the process id. Useful for diagnostics and tests; no ownership.

---

## 7. Safety and failure

- Raw syscalls remain inside `unsafe`.
- Pointer arguments are trusted. A bad address is a process-level fault, not a
  language error. Safe wrappers, when added, must validate lengths and
  NUL-termination themselves.
- There is no automatic fd ownership. `pipe`, `open`, `dup2` and `close` are
  manual; the shell must close every fd it creates.
- `execve` failure is a normal return and must be reported to the shell; do not
  assume success.
- `fork` can fail (`EAGAIN`/`ENOMEM`); the shell must report it and continue.
- If a write to a pipe is interrupted, `write` may return `-EINTR`; this milestone does
  not restart automatically. The shell retries `EINTR` explicitly.

---

## 8. IR, backends and single-source tables

Changes required in each layer:

1. `compiler/ir.zcr`: add names to the syscall whitelist; keep the six-argument
   limit.
2. `compiler/backend.zcr` and `compiler/backend_arm64.zcr`: add numbers to the
   per-target tables and keep the existing error normalization.
3. `compiler/backend_llvm.zcr`: add numbers to the macOS/Linux tables; existing
   inline-assembly shapes are reusable.
4. `rt/zcr.zcr`: add raw wrappers and the `sys_wait_code` helper.
5. `spec/v0.md`: update the syscall section and the whitelist.
6. `tests/syscalls.sh`: assert that all implementations agree on the name set
   and per-target numbers.
7. `tests/process.sh` (new): behavior tests per executable target.

The name/number tables are duplicated by necessity (each backend is a separate
implementation). The test asserts equality; this is the same pattern already
used for the five existing syscalls.

---

## 9. Process-primitives milestone: a minimal shell

The first consumer is a shell written in Zincar. This milestone is intentionally small:

- execute a command by path (absolute or relative to cwd),
- pass arguments,
- `|` pipeline,
- `<`, `>`, `2>` redirection,
- `;` and `&&` sequencing,
- `exit` status is the last command's normal-exit code.

Not in this milestone: variables, globbing, `cd`, `PATH` search, job control, signals,
here-documents, quoting beyond simple whitespace.

`PATH` search and `cd` need `access`/`chdir` and belong to the follow-up environment/filesystem
milestone. Environment inheritance also belongs there. This milestone's tests use absolute paths
to helper binaries built by the test suite, so no host command names are required.

Acceptance:

- two Zincar helper programs connected by a pipe produce the expected bytes;
- `>` writes the expected file, `<` reads it back;
- a failing `execve` prints an error and returns a non-zero status;
- every child is reaped and every fd is closed (checked by a leak test);
- the same script passes on macOS arm64, macOS x86-64 and Linux x86-64.

---

## 10. Test matrix

Per executable target (skip with a clear message when the target cannot run):

| case | expectation |
|---|---|
| `fork` + child `exit(7)` + `wait4` | parent observes 7 |
| `wait4(-1, ...)` with two children | both reaped, any order |
| `wait4(..., WNOHANG)` with no exited child | returns 0 |
| `execve` helper with args | helper's output and status correct |
| `execve` missing path | returns `-ENOENT`, process continues |
| `pipe` write/read | bytes preserved; EOF after close |
| `dup2` stdout to pipe | bytes arrive on the read end |
| invalid fd | `-EBADF` |
| shell pipeline | output equals the direct helper output |
| shell redirection | file contents and exit status correct |
| fd leak check | no extra fds after a command |

The test suite compiles helpers with `zincar1` and `zincar-as`; it does not
depend on `/bin/sh`, `/bin/echo` or host utilities.

---

## 11. Deferred and open questions

- **Environment inheritance**: native `_start` exposes argc/argv but not envp;
  the LLVM x86 wrapper uses libc `main`, which also does not receive envp.
  The follow-up environment milestone must define `zcr_envp(sp)` (walk past argv's NULL) or another mechanism.
- **`PATH` search**: needs `access` (macOS 33, Linux 21) and environment.
- **`chdir`**: macOS 12, Linux 80. Needed for shell `cd`.
- **Signals and job control**: `kill`, `wait` status decoding, SIGINT/SIGPIPE.
- **`CLOEXEC`**: `pipe2` is not available on macOS; use `fcntl`/`F_SETFD` or
  explicit closes. Decide before the shell grows.
- **Terminal raw mode** (editor): `ioctl`/`tcgetattr` are outside this milestone.
- **`posix_spawn` / `vfork`**: not used. `fork` is the contract.
- **Windows**: native getpid and file operations (see `spec/platform.md §4.7`);
  process syscalls (`fork`/`execve`/`wait4`/`pipe`/`dup2`) are rejected at compile time.

---

## 12. Rollout

1. Land this document and the extended whitelist table; keep the existing five
   syscalls unchanged.
2. Add numbers and wrappers for `fork`, `execve`, `wait4`, `pipe`, `dup2`,
   `getpid` in IR, native backends and LLVM.
3. Add `tests/process.sh` and make it pass on all three executable targets.
4. Write the minimal shell and its pipeline/redirection/leak tests.
5. Only then start the follow-up milestone: environment, `PATH`, `chdir`, filesystem helpers, and
   the editor/package-manager work.

The existing golden files, default native path and bootstrap chain must remain
untouched by these changes except for the new syscall names and numbers.