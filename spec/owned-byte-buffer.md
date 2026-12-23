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
`defer`. Functions returning `f64` or `f32` cannot declare an owner in this version:
cleanup does not yet preserve a floating-point return. A new owner is empty
and allocates nothing. Ordinary syntax cannot
copy, reassign, pass by value, or directly inspect an owner. Returning a
local owner requires the dedicated result form described below. An operation's first
argument must name it directly; while a potentially mutating operation is
being evaluated, its remaining arguments cannot access the same owner.

- `bytes_len(buffer)` returns the logical byte count.
- `bytes_reserve(buffer, capacity)` grows if needed without changing length
  or data. `bytes_append(buffer, src)` appends the entire byte slice or array,
  or the complete decoded literal and formatted segments of a direct f-string
  `bytes_append(buffer, f"...")`. A formatted append evaluates its placeholders
  once left to right while the owner is borrowed (placeholders cannot access the
  same owner), accepts the f-string types in §3.29, and formats directly into
  the reserved storage without an intermediate heap string. Literal segments
  preserve embedded NUL and arbitrary bytes; `str` placeholders contribute the
  bytes before their first NUL. These operations return zero on success, `-34`
  for negative/overflow/over-limit counts, or the negative allocator error.
  Reported failure leaves existing contents, length and capacity unchanged; a
  formatted append validates and measures everything before one reserve/commit,
  so it never leaves a partial formatted prefix. An empty formatted append
  returns zero without changing the owner, even at its capacity ceiling.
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

## Call-scoped mutable borrow

A known ordinary safe helper can take `out: mut owned_bytes`, called as
`helper(mut buffer, ...)`. The caller remains the owner. The helper can run
the same checked byte operations and reborrow to another known safe helper;
it cannot copy, rebind, release, or return the borrow. A borrow may not
escape to a value, collection, view, unsafe/generic function, or C ABI.
`mut owned_bytes` is a parameter form only, not a stand-alone type.

```zincar
fn replace(out: mut owned_bytes, data: readonly u8[]) i64 {
    bytes_clear(out);
    return bytes_append(out, data);
}
```

The borrow starts at its argument position. Later arguments cannot access
the owner, and the same owner cannot fill two borrow parameters in a call.
Different owners can be passed together. Existing data and capacity survive
a failed reserve or append; a failed operation does not roll back earlier
successful operations such as `bytes_clear`. The private owner state is
stack-backed, and a borrow passes only an internal address, with no extra
allocation or byte copy.

## Handing storage to another owner

`bytes_take(dst, src)` replaces the storage of a named destination with
the storage of a distinct local source. A helper may receive the destination
as `mut owned_bytes`, build bytes in a local source, then pass the storage
back without moving the payload. The source cannot be a borrowed buffer or
the same binding as the destination. Neither owner can have a live borrow
or have been released.

The operation keeps both capacity limits. It returns `-34` and changes
neither buffer if the source **capacity**, not only its length, exceeds the
destination's ceiling. Otherwise it releases the old destination storage,
transfers the mapping and its length/capacity, resets the source to an empty
reusable owner, and returns zero. Taking from an empty owner replaces the
destination with that owner's empty storage. No allocation or payload copy
is performed. Automatic cleanup still applies to both owners; the mapping
is released by its new owner alone. This does not introduce owner assignment or a new `Text` type.

## Returning a local owner

An ordinary safe non-entry, non-generic function can declare an
`owned_bytes` result and return a named local owner:

```zincar
fn make() owned_bytes {
    let bytes = owned_bytes();
    return bytes;
}

fn main() i64 {
    let bytes = make();
    return bytes_len(bytes);
}
```

Bind the call directly with `let name = call(...)` at the top of an ordinary
safe body before any user `defer`. Returning an owner moves its allocation
and capacity limit without allocating or copying payload. The callee still
runs defers and cleans other locals; the returned mapping is cleaned only by
its new owner. Discarding the result, using a borrowed or released owner
as the result, or reaching the end without a return is rejected. This
result form is not a general first-class type: it cannot appear in a
record, generic carrier, C ABI signature, or ordinary value expression.
It guarantees ownership of storage, not that the bytes are valid UTF-8.

## Call-scoped read-only view

Use `bytes_view(buffer)` only as an immediate argument to a known safe helper
parameter declared `src: scoped readonly u8[]`. Ordinary byte slices, byte arrays and
literals can still be passed to that helper without changing call syntax.

```zincar
use std.json;

fn inspect(src: scoped readonly u8[]) i64 {
    let value = json::parse(src);
    return json::error_code(value);
}

fn check_record() i64 {
    let line = owned_bytes();
    let literal: readonly u8[] = "{\"ok\":true}";
    if (bytes_append(line, literal) < 0) { return 1; }
    return inspect(bytes_view(line));
}
```

The view covers the owner's initialized bytes, not the unused capacity.
Creating or forwarding the view does not allocate or copy bytes. The owner
is inaccessible from that argument through the return of the call. A later
argument cannot read, grow, clear, release, or borrow it again. Different
owners can be passed together. A mutable borrow may lend its owner's bytes
to a nested scoped helper, then resume normal use after the call.

A scoped parameter can be indexed, measured, or forwarded to another scoped
parameter, including as a checked subrange such as `src[lo..hi]`.
`slice_overlaps`, the source position of `slice_copy`, the input of `bytes_append`,
and `write_view` consume it synchronously. The view and its subranges cannot be stored,
returned, converted to an address (even in an unsafe block), or passed to
an ordinary slice parameter, unsafe function, generic function, FFI, or delayed
call. Returning copied bytes, lengths or address-free metadata is fine.

`std.json` consumes these views in its parser, iteration and checked writer
paths. `json::Value` and the iterator contain offsets, not views: use those
offsets only against the original input. The slice-returning `string_raw` and
`number_raw` still require ordinary input slices. To consume a scoped range,
forward it directly, for example to `io::write_all`. A growing line reader can
feed already accumulated bytes to these APIs without a second input copy;
the reader still accumulates bytes from its scratch buffer and the writer still
emits output.

## File ownership is separate

File ownership remains a separate problem. Checked code now requires explicit
unsafe authority for [raw close and replacement](raw-handle-authority.md); the
legacy raw directory state is also unsafe. This is only a prerequisite, not a
File type: a future owner must keep its handle private and enforce the checked
boundary for the entire compilation. Closing a file owner must consume it
once even if the OS reports an error.
