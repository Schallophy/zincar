# Local file owners

Checked code can initialize a file in a direct ordinary function statement.
The path is a `str`. Each open creates a local owner, not a
numeric descriptor. It cannot be copied, reassigned, returned, passed by value
or inspected as an ordinary value. Ownership itself cannot be a parameter.
This feature does not support global storage, generic functions, foreign functions,
conditional declarations, or floating-point returns.

Open with an explicit access policy:

- `let file = file_open_read(path);` opens an existing file for reading.
- `let file = file_open_truncate(path, mode);` opens for writing: create a
  missing file, or truncate the existing file immediately **at open**.
- `let file = file_open_append(path, mode);` opens for writing: create a
  missing file, or preserve the existing bytes. Every OS write goes to the
  current end; separate writes can interleave with another appender.

Creation modes must be integers from 0 through 511 (POSIX 0000–0777),
otherwise the open fails with `-22` before touching the path. On POSIX the
mode applies only to newly created files, subject to umask; it does not change
existing permissions. Windows uses the OS default ACL instead of this mode.
A destination path, including symlinks as the OS resolves them, is the caller's
choice; these are not exclusive creation or atomic replacement operations.
`file_read` requires a readable owner; the write operations require a
writable owner. The compiler rejects cross-use.

- `file_status(file)` returns zero if open succeeded or a negative errno (including `-22` for a null path).
- `file_read(file, view_mut(buffer))` takes a writable byte view and returns
  the count (zero at EOF with a nonempty view) or a negative error. On open
  failure it returns the original error; it never reads a negative handle.
  A zero-length view of a live file reads nothing.
- `file_write(file, data)` accepts a byte view (read-only or writable) or
  fixed byte array, including a direct nonescaping `bytes_view(owner)`
  or `argv_view(index)`. It returns the number of bytes transferred by a single OS
  write (which can be short, even if successful; at most 1 GiB per call), or a
  negative error. It does not retry. A zero-length view of a live file returns
  zero without writing. A failed open returns its original error even for an
  empty view.
- `file_write_all(file, data)` takes the same input and returns the full
  byte count on success. It retries interrupted writes (`-4`) and keeps
  writing the remaining tail after a short successful write. Zero progress
  on nonempty input is `-5`. On error it returns the negative error, but a
  prefix may already have been written. Not a transaction or atomic record.
- `file_close(file);` is an optional direct statement that discards the
  OS result. `let status = file_close_checked(file);` is a direct immutable
  binding that returns zero or the negative close error; if open failed it
  instead returns the original open error and does not call close. Both
  consume before invoking the OS, even on failure. Neither retries, and
  later use or another close is a compile error. Automatic cleanup also
  consumes, discarding errors. Neither kind of close guarantees durability
  or calls a synchronization operation such as `fsync`.

Declare owners before registering user `defer` statements. On normal
and early checked `?` returns, reached user defers run first, then initialized
owners clean up in reverse declaration order (including byte owners).
Failed opens have nothing to close. Traps and process exit are not language
cleanup paths. Use `--safe`: the unchecked bootstrap dialect still has raw
numeric operations and cannot declare a file owner. Code intentionally using
unsafe raw operations is responsible for the associated handle lifetime.
No transfer, inherited-handle adoption, locking or directory API is
provided by this slice.

## Propagate errors with `?`

In an ordinary checked function returning the standard `Result<T,i64>`,
append `?` to a direct File call in a checked binding. It passes through
the exact negative errno and runs normal return cleanup. The short form
`file := file_open_read(path)?` creates the same immovable File owner, not
a reassignable descriptor. Scalar results such as
`count := file_read(file, view_mut(buffer))?` are ordinary inferred mutable
locals. All existing owner and borrow restrictions still apply:

```zincar
import "std:result";

fn copy_one_chunk(src: str, dst: str) result::Result<i64,i64> {
    let input = file_open_read(src)?;
    let output = file_open_truncate(dst, 384)?;
    var buffer: [4096]u8 = [];
    let count = file_read(input, view_mut(buffer))?;
    let written = file_write_all(output, buffer[0..count])?;
    let closed = file_close_checked(output)?;
    return result::Result<i64,i64>.Ok(written);
}
```

This example deliberately copies at most one chunk. Use a nonempty buffer
and repeat until a successful count of zero for a full copy. A zero-length
buffer instead returns a successful zero without attempting a read, so
that zero alone does not establish EOF.

The three open functions bind a File only after successful open. If a later
open fails, earlier live owners still close. `file_read`, `file_write`,
`file_write_all`, `file_status` and `file_close_checked` bind the original
nonnegative result as `i64`. A short successful `file_write` is still a short
successful write; `?` does not retry it or roll back a written prefix.
Automatic close discards its own errors and never replaces an earlier
error. Use checked close with `?` when that close error should be returned
to the caller. Its File is consumed even on failure, and automatic cleanup
does not retry. The explicit non-`?` forms retain all existing behavior.
This syntax does not create a first-class `Result<File,E>` or a transferable
File value.

## Scoped File parameters

A known ordinary checked helper can take an exclusive call-duration loan:

```zincar
fn pull(input: mut File(read), out: []mut u8) i64 {
    return file_read(input, out);
}

fn read_file(path: str) i64 {
    let input = file_open_read(path);
    var bytes: [4096]u8 = [];
    return pull(mut input, view_mut(bytes));
}
```

`mut File(read)` accepts an open-for-reading owner; `mut File(write)`
accepts an append or truncate owner. The names are contextual syntax on
parameters, not general types. `mut` grants temporary exclusive access to the
stream's state (including its position), not stronger read/write rights.
Both permissions can check status; only the declared permission can do I/O.
A failed open may be borrowed, but still returns the same original errno
and never issues a syscall with that error as a descriptor.

Evaluate arguments from left to right. The loan begins at its argument and
ends after the direct call and its cleanup. The caller cannot access the
owner from later arguments, and one call cannot borrow the same owner
twice. A helper may reborrow to another eligible direct helper, without
changing permission. The parent borrower is paused while that call runs.
File loans cannot cross a foreign, unsafe, generic or indirect call; they
cannot be stored, returned, rebound, captured by defer, or used as raw
descriptors. Neither close form accepts a borrower. On return, error
propagation or a caller defer, only the caller's own registration cleans up
the original owner; the loan adds no close registration.

Use `line_reader::init_file()` and
`line_reader::next_file(mut reader, mut input, scratch, out)` for fixed
buffered lines from a readable owner. Keep the same input and scratch
storage so the reader's prefetched bytes and position stay consistent.
The reader never stores the File or the loan. Raw descriptor APIs,
including caller-owned stdin, remain available.

See [streamed copy](../examples/file-copy.zcr) and
[dynamic read-all](../examples/file-read-all.zcr).

## Scoped read-only inputs

An ordinary non-entry safe function can take one `scoped Input` parameter.
A checked direct call passes a readable File as `mut file`, another Input as
`mut source`, or borrows process stdin with the direct argument
`stdin_input()`. This is a parameter capability, not a storable value or
an owner. The same File cannot also be borrowed or accessed by later
arguments in the call. The caller stays responsible for File cleanup and
can still use `file_close_checked` after the loan ends. Stdin is never opened
or closed by this capability. Opening a file that happens to receive the
same descriptor number as stdin does not change its ownership.

```zincar
fn first(source: scoped Input, out: []mut u8) i64 {
    return input_read(source, out);
}
fn from_file(path: str, out: []mut u8) i64 {
    let file = file_open_read(path);
    return first(mut file, out);
}
fn from_stdin(out: []mut u8) i64 {
    return first(stdin_input(), out);
}
```

`input_read(source, out)` performs one read into a writable byte view: a
positive count, zero at EOF or on an empty view of a live source, or negative
errno (including a File's original open failure). It does not retry or expose
a numeric descriptor. There is no close, write, storage, return, rebinding,
or deferred capture of an Input. Unsafe, generic, C ABI and entry functions
cannot declare this parameter. Stdin is an ambient stream; this does not
serialize other code or threads that read the same process stdin.

Use `line_reader::init_input()` and
`line_reader::next_input(mut reader, mut source, scratch, mut line, limit)`
for the growing line reader. Keep the same source and scratch for the
whole stream, since a refill may read ahead. The fixed readers and the
manual descriptor/File APIs remain supported as explicit options.
