# Owned UTF-8 text

`Text` owns a length-bearing sequence of valid UTF-8 bytes. It is
distinct from the C-style `str` and the unvalidated `owned_bytes`.
The empty value has no allocation. Build and consume it in safe code:

```zincar
import "lib/stdio.zcr"

fn empty() Text {
    let t = text()
    return t
}

fn print_bytes(t: scoped []u8) i64 {
    return io::write_all(io::STDOUT, t)
}

fn main() i64 {
    let message = empty()
    if (text_append(message, "你好") != 0) { return 1; }
    if (print_bytes(text_view(message)) < 0) { return 1; }
    return 0
}
```

The example's `io` module is provided by `lib/stdio.zcr`.
See [text-join](../examples/text-join.zcr) for an executable example
that validates, joins and writes command-line arguments.

- `let name = text()` is the ergonomic auto-growing choice. A nonnegative
  integer literal in `text(limit)` instead supplies a capacity ceiling.
- `text_len(name)` counts **bytes**, not Unicode scalar values or display
  characters. Embedded NUL is a byte, not an end marker. A literal, byte
  slice, byte array, or scoped byte view can be appended.
- `text_append(name, segment)` returns 0 on success, `-84` for malformed
  UTF-8, `-34` if capacity would exceed the limit, or the allocator's error.
  Each segment must be independently valid: truncated multibyte characters
  are rejected, not deferred into a later segment. A rejected append has
  no visible effect on existing data or length. Validation is complete
  before appending. Appending copies the input once into the owner; growth
  can also copy the previous contents into a new allocation.
- `text_view(name)` lends initialized bytes to a `scoped []u8` parameter
  without copying or allocating. The view cannot escape or overlap a mutation
  of the same owner. The raw byte mutation and release operations do not
  accept `Text`, even in an unsafe block.
- `fn make() Text` returns a named local `Text` directly, transferring
  ownership without allocating or copying the payload. The caller binds
  the result with `let name = make()`. Like owned byte results, this first
  version is limited to ordinary safe non-entry functions and direct
  bindings before `defer`. Automatic cleanup frees each allocation once.

This is not yet a general value type for fields, generic containers,
copying, named text slicing, normalization, or C ABI. A scoped view of
Text is an ordinary byte view and a byte subrange need not be valid UTF-8.

## Streaming into Text without a second copy

`text_swap_bytes(text_owner, byte_owner)` validates the byte owner's
initialized bytes and swaps the two storage mappings without copying
payload or allocating. The previous Text contents become ordinary bytes,
and that buffer can be cleared and refilled. The owners keep their respective
capacity limits. Either transferred capacity exceeding a ceiling returns
`-34`; malformed incoming UTF-8 returns `-84`. On either error, both
owners remain unchanged. The byte source must be a named local owner,
not a borrowed buffer.

[text-lines](../examples/text-lines.zcr) uses this after its growing line
reader to validate UTF-8 from stdin, preserving LF, CRLF, embedded NUL,
and an unterminated final line. It emits previous valid lines, then stops
at a malformed line with its physical line number.

A statically known ASCII literal still takes the checked storage path, but
the compiler proves the segment valid from its literal bytes rather than
generating a runtime UTF-8 scan. Non-ASCII literals use the same strict
validator as dynamic input.
