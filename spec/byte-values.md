# Local byte values and owning snapshots

```zincar
fn main() i64 {
    let payload = byte_value(1024)
    let initial: [3]u8 = [10, 20, 30]
    if bytes_append(payload, initial) != 0 { return 1; }

    let edited = payload
    let original = byte_snapshot(payload)
    if bytes_write(edited, 1, 42) != 0 { return 2; }
    return bytes_read(original, 1)     // 20
}
```

- `let name = byte_value([limit])` creates an empty value. The optional
  literal is a hard ceiling in bytes, not a preallocation. A direct
  `let copy = name` produces a logically independent mutable value.
- `let frozen = byte_snapshot(name)` retains a whole read-only snapshot
  of a byte value or another snapshot. It keeps the captured bytes alive
  even after the source owners exit. An ordinary safe non-entry function
  can return a named snapshot as `ByteSnapshot`; bind that result directly.
- `bytes_len`, `bytes_read`, and `bytes_view` apply to both. The view
  is read-only and may only be passed directly to a `scoped []u8`
  consumer; it cannot escape. An incompatible borrow is a compile error.
- `bytes_append` appends a whole byte array or view; `bytes_write` writes
  a single checked byte at a checked index. Both reject a snapshot.
  Invalid positions/values or exceeding the limit return `-34`; an
  allocation failure returns the allocator error without publishing any
  change. Compute a coordinate from the destination length before using that
  name as a mutating operation's first argument, since subsequent arguments
  may not read its old contents through another path.
- Bindings are direct outer-function `let` bindings before explicit
  `defer`; storage is cleaned automatically. Values are not yet general
  parameters, aggregate fields, reassignable locals, or ABI objects.
  There are no subrange-owning snapshots in this version.

Retaining a nonempty value or taking a snapshot shares its backing without
allocating or copying payload bytes. A subsequent write to a shared value
copies its initialized prefix, then modifies the unique backing; an
exclusive in-capacity write does not copy or allocate storage. The
representation is private. `owned_bytes` remains the separate move-only
buffer with explicit operations; arrays and slices remain the direct
fixed-capacity choices. These features do not impose row layouts or
promise a generic List or Map API.
