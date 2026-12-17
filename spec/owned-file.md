# Local file owners

Checked code can initialize a file in a direct ordinary function statement.
The path is a `str`. Each open creates a local owner, not a
numeric descriptor. It cannot be copied, reassigned, returned, passed to
another function or inspected as an ordinary value. The first version does
not support parameters, global storage, generic functions, foreign functions,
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

See [streamed copy](../examples/file-copy.zcr) and
[dynamic read-all](../examples/file-read-all.zcr).
