# Local owned bytes

A local owned byte buffer grows on demand without exposing a pointer, slice,
numeric handle, or copyable value. The compiler releases any allocated bytes
when the enclosing function returns, including on checked `?` failure.

```zincar
fn make_bytes() i64 {
    let buffer = owned_bytes(4096); // optional maximum capacity in bytes
    var data: [3]u8 = [65, 66, 67];
    if (bytes_append(buffer, data) < 0) { return 1; }
    return bytes_read(buffer, 0);
}
```

Declare a named owner with `let name = owned_bytes()` or a nonnegative
integer-literal maximum. In this first version declarations must be direct
statements of a nongeneric ordinary safe function, before any registered
`defer`. Functions returning `f64` cannot declare an owner in this version:
cleanup does not yet preserve a floating-point return. A new owner is empty
and allocates nothing. Ordinary syntax cannot
copy, reassign, return, pass, or directly inspect an owner. An operation's first
argument must name it directly; while a potentially mutating operation is
being evaluated, its remaining arguments cannot access the same owner.

- `bytes_len(buffer)` returns the logical byte count.
- `bytes_reserve(buffer, capacity)` grows if needed without changing length
  or data. `bytes_append(buffer, src)` appends the entire byte slice or array.
  These return zero on success, `-34` for negative/overflow/over-limit counts,
  or the negative allocator error. Reported failure leaves existing contents,
  length and capacity unchanged. Reserve may retain existing capacity.
- `bytes_read(buffer, i)` returns the byte (0–255); `bytes_write(buffer, i, v)`
  returns zero on success. Invalid index/value returns `-34` and does not write.
- `bytes_copy_to(buffer, out)` copies into a writable slice and returns the
  count, or `-34` without modifying a short destination. `bytes_clear(buffer)`
  returns zero, resets length and retains capacity; stale bytes cannot be read.
- `bytes_release(buffer);` may be used as a direct statement of the owner
  function. Later use or a second release is a compile error. No conditional
  release or first-class owner transfer is available yet.

Growth may temporarily require both old and new storage. An optional ceiling
limits capacity, not peak RSS; there is no default line length/capacity ceiling
below the signed size representation. If the runtime fails to free an
internally held mapping, execution terminates with an internal-error status.
Normal cleanup runs user defers first, then releases initialized owners in
reverse declaration order. Trap and explicit process termination do not
guarantee cleanup.

The fixed-capacity line reader can eventually share its scanner with a growing
reader, but growth must happen before the scanner drains an overlong record.
This change does not expose a borrowed view or implement the growing reader.
An existing slice parser must use an explicit copy until a nonescaping view
or owner-aware input operation is defined.

## File ownership is separate

A file owner's numeric descriptor must not be releasable through checked raw
APIs. `sys_close(i64)`, `io::close(i64)`, `lock::close(i64)`, and the legacy
raw directory handle's `dr_close` can close a caller-selected numeric
descriptor. Audit all such surfaces, including descriptor-replacing `dup2`
and aliased/inherited platform handles. Prefer explicit unsafe raw authority
over a hidden global registry; the checked file owner's close must consume
ownership once even when the OS reports failure. Do not change the existing
raw APIs as part of this byte-owner change.
