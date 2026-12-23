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
- `let frozen = byte_snapshot(name)` initially retains a whole read-only snapshot
  of a byte value or another snapshot. It keeps the captured bytes alive
  even after the source owners exit. An ordinary safe non-entry function
  can return a named snapshot as `ByteSnapshot`; bind that result directly.
- `bytes_len`, `bytes_read`, and `bytes_view` apply to both. The view
  is read-only and may only be passed directly to a `scoped readonly u8[]`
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

Retaining a nonempty value or taking a snapshot shares its backing without
allocating or copying payload bytes. A subsequent write to a shared value
copies its initialized prefix, then modifies the unique backing; an
exclusive in-capacity write does not copy or allocate storage. The
representation is private. `owned_bytes` remains the separate move-only
buffer with explicit operations; arrays and slices remain the direct
fixed-capacity choices. These features do not impose row layouts or
promise a generic List or Map API.


## Owning read-only subranges

```zincar
let part = byte_snapshot(payload)
let status = bytes_narrow(part, 4, 12)
if status != 0 { return 1; }
let compact = byte_value(8)
if bytes_append(compact, bytes_view(part)) != 0 { return 2; }
```

`bytes_narrow(snapshot, start, end)` modifies only the named snapshot's
range metadata. Bounds are relative to its current visible bytes and
half-open: `0 <= start <= end <= bytes_len(snapshot)`. Negative,
out-of-range and unrepresentably large unsigned bounds return `-34`
without changing the current range. Both endpoints are evaluated once
left to right. Compute endpoints that read this snapshot before calling,
since narrowing changes its metadata. An empty range at any valid offset
is allowed. Range
access through `bytes_len`, `bytes_read`, or `bytes_view` is relative
to the current window, never to the earlier backing's start.

Narrowing does not allocate, copy, or release the backing. The window
remains valid after the original owner or an intermediate snapshot
drops. The underlying bytes are read-only; narrowing is disallowed while
a scoped view of the same snapshot is active. To keep two independently
narrowable windows, take a separate snapshot of the first before narrowing
it; the new snapshot starts at the original window's current visible range.

A small window, even an empty one cut from a nonempty backing, retains
the whole original allocation. For independent storage, append the
window's scoped view into a fresh `byte_value` with a suitable ceiling,
as shown above. This copies only the visible bytes, uses no allocation
for an empty window, and reports capacity or allocation failure without
changing either the source or destination. It is independent storage, not
a promise of exact physical allocation size.
