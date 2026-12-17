# Local readable file owner

Checked code can use `let file = file_open_read(path)`, with a `str` path,
in a direct ordinary function statement. This creates a local owner, not a
numeric descriptor. It cannot be copied, reassigned, returned, passed to
another function or inspected as an ordinary value. The first version does
not support parameters, global storage, generic functions, foreign functions,
conditional declarations, or floating-point returns.

- `file_status(file)` returns zero if open succeeded or a negative errno (including `-22` for a null path).
- `file_read(file, view_mut(buffer))` takes a writable byte view and returns
  the count (zero at EOF with a nonempty view) or a negative error. On open
  failure it returns the original error; it never reads a negative handle.
  A zero-length view of a live file reads nothing.
- `file_close(file);` is an optional direct statement. It consumes the file
  before invoking the OS, even on failure, and later use or another close is
  a compile error. This read-only version does not report close errors or
  retry a failing close. Automatic cleanup uses the same consuming operation.

Declare owners before registering user `defer` statements. On normal
and early checked `?` returns, reached user defers run first, then initialized
owners clean up in reverse declaration order (including byte owners).
Failed opens have nothing to close. Traps and process exit are not language
cleanup paths. Use `--safe`: the unchecked bootstrap dialect still has raw
numeric operations and cannot declare a file owner. Code intentionally using
unsafe raw operations is responsible for the associated handle lifetime.
No transfer, inherited-handle adoption, locking, writing or directory API is
provided by this slice.

See [streamed copy](../examples/file-copy.zcr) and
[dynamic read-all](../examples/file-read-all.zcr).
