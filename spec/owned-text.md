# Owned UTF-8 text

`Text` owns a length-bearing sequence of valid UTF-8 bytes. It is
distinct from the C-style `str` and the unvalidated `owned_bytes`.
The empty value has no allocation. Build and consume it in safe code:

```zincar
use std.io

fn empty() Text {
    let t = text()
    return t
}

fn main() i64 {
    let message = empty()
    if (text_append(message, "\xe4\xbd\xa0\xe5\xa5\xbd") != 0) { return 1; }
    if (io::write_bytes_line(io::STDOUT, text_view(message)) < 0) { return 1; }
    return 0
}
```

See [text-join](../examples/text-join.zcr) for an executable example
that validates, joins and writes command-line arguments.

- `let name = text()` is the ergonomic auto-growing choice. A nonnegative
  integer literal in `text(limit)` instead supplies a capacity ceiling.
- `text_len(name)` counts **bytes**, not Unicode scalar values or display
  characters. Embedded NUL is a byte, not an end marker. A literal, byte
  slice, byte array, or scoped byte view can be appended. A direct f-string
  `text_append(name, f"...")` appends all decoded literal bytes and formatted
  placeholders from §3.29; builder literal segments preserve embedded NUL,
  while `str` placeholders contribute the bytes before their first NUL. No
  `std.io` import is required for integer, `bool`, or `str` placeholders;
  `f32`/`f64` placeholders use the internal format providers supplied by
  `use std.io` (or explicitly loaded format modules).
- `text_append(name, segment)` returns 0 on success, `-84` for malformed
  UTF-8, `-34` if capacity would exceed the limit, or the allocator's error.
  Each segment must be independently valid: truncated multibyte characters
  are rejected, not deferred into a later segment. A rejected append has
  no visible effect on existing data or length. Validation is complete
  before appending. Appending copies the input once into the owner; growth
  can also copy the previous contents into a new allocation.
  A formatted append follows the same status order and atomicity: all
  placeholders are evaluated once left to right while the owner is borrowed
  (the owner cannot be accessed from a placeholder), every literal and `str`
  segment is independently validated first (`-84`), then overflow/limit
  (`-34`) and allocation are checked before one reserve/commit; no partial
  prefix is published, contents/length (and capacity on failed reserve) stay
  unchanged on failure, and an all-empty append returns 0 without mutation.
  Formatting uses stack scratch and copies directly into the owner with no
  intermediate heap string.
- `text_view(name)` lends initialized bytes to a `scoped readonly u8[]` parameter
  without copying or allocating. The view cannot escape or overlap a mutation
  of the same owner. The raw byte mutation and release operations do not
  accept `Text`, even in an unsafe block.
- `fn make() Text` returns a named local `Text` directly, transferring
  ownership without allocating or copying the payload. The caller binds
  the result with `let name = make()`. Like owned byte results, this first
  version is limited to ordinary safe non-entry functions and direct
  bindings before `defer`. Automatic cleanup frees each allocation once.

An ordinary safe, concrete, non-entry function may declare a read-only
parameter `value: Text`. Pass a named owner or an existing read-only Text
parameter directly, as in `byte_count(message)`. The argument lends
storage for the call, without moving ownership, allocating or copying
payload:

```zincar
fn byte_count(value: Text) i64 {
    return text_len(value)
}
```

The callee may inspect its length, pass it to another read-only Text
parameter, or lend a byte view to a scoped consumer. Several simultaneous
read-only arguments can name the same owner. A mutable operation on that
owner in a later argument is rejected while the loan is active. The
callee cannot append, swap storage, copy the binding, return the owner or
its scoped byte view, capture the parameter in a defer, or pass it to FFI.
The caller can mutate its owner again once the call completes.

A direct `let snapshot = original` can retain a snapshot of a Text
constructed in the same function. The snapshot starts with the same bytes
and may be returned just like the original. Appending to a shared value
detaches it without changing its other owners. If allocation fails, no
owner's bytes or length change. A received snapshot can be read, appended
to, or transferred again; it cannot itself be the source of a new copy
in this stage.

This is not yet a general value type for fields, generic containers,
named text slicing, normalization, or C ABI. A scoped view of
Text is an ordinary byte view and a byte subrange need not be valid UTF-8.

## Streaming into Text without a second copy

`text_swap_bytes(text_owner, byte_owner)` validates the byte owner's
initialized bytes and swaps the two storage mappings without copying
payload or allocating. The previous Text contents become ordinary bytes,
and that buffer can be cleared and refilled. The owners keep their respective
capacity limits. Either transferred capacity exceeding a ceiling returns
`-34`; malformed incoming UTF-8 returns `-84`. On either error, both
owners remain unchanged. A statically known snapshot or its prepared origin
cannot be used in a raw swap. If a function-returned Text holds such
prepared backing at runtime, the swap returns `-22` and leaves both
owners unchanged. The byte source must be a named local owner, not a
borrowed buffer.

[text-lines](../examples/text-lines.zcr) uses this after its growing line
reader to validate UTF-8 from stdin, preserving LF, CRLF, embedded NUL,
and an unterminated final line. It emits previous valid lines, then stops
at a malformed line with its physical line number.

A statically known ASCII literal still takes the checked storage path, but
the compiler proves the segment valid from its literal bytes rather than
generating a runtime UTF-8 scan. Non-ASCII literals use the same strict
validator as dynamic input.

## Fallible Text results

A safe, ordinary non-entry function can return the standard
`result::Result<Text,E>` after `use std.result`; `E` must be a
concrete integer or `bool`. The authenticated standard carrier is required,
not a similarly named user enum. Return `Ok(local_text)` to transfer the
local owner or `Err(error)` to return its scalar error. Both run normal
cleanup. On success, the callee gives up the Text mapping before cleanup;
only its new owner may release it.

In a checked function, consume this result directly with
`let value = make(...)?` at the top of the function body before user
defers. On success the binding owns the Text, without copying payload.
On failure the enclosing standard `Result` receives the same error with
the same error type, and no Text binding is created. Already initialized
local resources still clean up. The enclosing success type may be Text
or an existing scalar. Scalar Result propagation into an owning Text
result is also supported.

The owning carrier cannot be passed, stored as an ordinary copyable enum,
or implicitly discarded. This is a return-and-consume mechanism, not
general owning enum fields. See
[text-prefix-result](../examples/text-prefix-result.zcr) for a complete
script that writes nothing if validation fails.

A wrapper may also return a direct call with the identical owning result
type: `return make(...)`. The callee writes the result into the caller's
destination without creating an intermediate result slot. The wrapper's
cleanup and defers still run; this does not promise a tail call.

### Consuming match

`match (make(...))` evaluates a direct owning Result call once and requires
both `Ok` and `Err` arms. `Ok(value)` binds a Text owner visible only in
that arm; `Ok(_)` discards it with the same cleanup. The Err arm receives
only the scalar error and owns no Text. There is no payload copy.

The successful arm's allocation is released on fallthrough, return,
checked error propagation, or a break/continue that leaves that arm.
A jump within the arm (for example a break from an inner loop or switch)
does not release it. A return that transfers the owner to the caller
empties the local owner before cleanup. Arm cleanup precedes outer
function defers; nested arms release in reverse entry order. This is
available in ordinary safe non-generic functions including `main`;
C export bodies and functions returning `f64` or `f32` are not supported.
