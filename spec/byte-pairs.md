# Byte-pair list values and owning snapshots

A byte-pair list stores rows of two unsigned bytes. This is a deliberately
small value container, not a generic list, vector of nested allocations, or
map. Checked code uses it without pointers or `unsafe`.

```zincar
fn keep_original() BytePairSnapshot {
    let positions = byte_pairs(32)
    if (byte_pairs_push(positions, 40, 42) != 0) { panic("cannot append"); }
    let edited = positions
    let original = byte_pairs_snapshot(positions)
    if (byte_pairs_set(edited, 0, 1, 99) != 0) { panic("cannot edit"); }
    return original
}

fn main() i64 {
    let original = keep_original()
    return byte_pairs_get(original, 0, 1)  // 42, after both lists are gone
}
```

## Operations and guarantees

- `let list = byte_pairs()` starts empty and grows on demand.
  `byte_pairs(limit)` accepts a nonnegative integer literal measuring the
  maximum **number of pairs**, not bytes. Initial creation never allocates.
- `let copy = list` makes an independent mutable value. A nonempty local
  copy starts by retaining the same backing storage without allocating or
  copying bytes; the first successful change to either shared value leaves
  the other unchanged. A unique backing with sufficient capacity is
  written in place. Geometric growth may allocate and copy the live bytes.
- `let saved = byte_pairs_snapshot(list)` retains the same storage as a
  **read-only owner**, not a scoped reference to the source variable. A
  named snapshot may itself be retained with the same operation or
  transferred as a `BytePairSnapshot` function result. An ordinary safe
  non-entry function returns its named local snapshot, and the caller
  immediately binds the result. The caller may read its bytes after both
  original and copied lists have dropped. Returning it is a move, not a
  payload copy. There is no conversion back to a writable list in this slice.
- `byte_pairs_len(owner)` returns the number of pairs.
  `byte_pairs_get(owner, row, column)` reads a byte (0–255) or returns `-34`
  for an invalid row or column. Indices start at zero; the column is 0 or 1.
- `byte_pairs_push(list, first, second)` appends one pair, and
  `byte_pairs_set(list, row, column, byte)` edits one byte in an existing
  pair. Mutators return zero on success, `-34` for invalid coordinates,
  a byte outside 0–255, or a capacity/representation limit, and a negative
  allocation error on failed growth or detachment. Argument expressions
  are evaluated once from left to right. Failure does not modify the list,
  any of its copies or snapshots, or their shared backing. Value changes
  never mutate another owner, even if it shared the same bytes at entry.
- `byte_pairs_view(owner)` lends the initialized bytes in row-major order
  without allocation or copying. It is only valid directly as a
  `scoped []u8` argument; it is not an owning snapshot. It cannot escape,
  be written through, or overlap a mutation of the same local owner.
  Separate value copies remain independent by copy-on-write.

New owners, snapshots, and copies require direct immutable local bindings
in the safe function body before user defers. “Immutable binding” means it
cannot be rebound; list mutation goes through these checked operations.
Values cannot be stored in fields, captured, passed as ordinary arguments,
rebound, sent across threads, or passed to a foreign function. Storage is
released automatically on normal function exit. As for other Zincar owners,
traps or explicit process termination do not guarantee cleanup.

Private reference-counting/backing layout is not an ABI. Current detach
copies the whole initialized payload (two bytes per live pair), not just the
edited pair; that cost is deliberately measurable. This feature does not
change non-copyable `owned_bytes`, UTF-8 `Text`, scoped views, or the
existing fixed-capacity APIs. General element ownership, nested container
fields, cross-thread sharing, and generic collection interfaces are separate
work.
