# Safe buffer operations: slice_copy and borrow direction

> Status: **slice_copy and slice_overlaps implemented; borrow/lifetime rules are design only.**
> This document adds no second slice API and no general borrow checker. It
> reuses `[]T`, `[]mut T`, `view_mut`, checked indexing/ranges and the
> existing `unsafe` boundary from [v0.md](v0.md).

## 1. slice_copy contract

`slice_copy(dst, dst_off, src, src_off, count) i64`

- `dst` must be a writable byte view `[]mut u8` (for example
  `view_mut(buf)[lo..hi]`). `src` must be a readable `[]u8` view, a
  `[]mut u8` view downgraded for the read, or a fixed `[N]u8` array.
  Other element types are compile-time errors, so strides are never mixed.
- The operands are evaluated once, strictly left to right: `dst`, `dst_off`,
  `src`, `src_off`, `count`.
- Offsets and count must be fixed-width integer scalars; untyped parameters are
  treated as `i64`. `bool`, `str`, pointers, fixed arrays and views are
  rejected at compile time. Values are not narrowed or silently truncated:
  signed negative values return `-22` (`EINVAL`); unsigned `u64` values with
  the sign bit set, and any span outside the slice, return `-34` (`ERANGE`).
  A `u16`/`u32` value such as 254/255 stays its full unsigned value; a
  high-bit `u64` is rejected as out of range, not converted to `-1`.
- Valid offsets lie in `[0, len]` bytes. The destination span is checked with
  `dst_off <= len(dst)` and `count <= len(dst) - dst_off` after the sign
  checks; the source span uses the same `len - off` subtraction. Subtraction
  happens only after `off` is proven non-negative and `<= len`, so wrap-around
  cannot turn an invalid range into a valid one.
- **All validation happens before the first load/store.** Any negative return
  leaves `dst` byte-for-byte unchanged.
- `count == 0` is valid at any offset in `[0, len]`, including null empty
  slices at offset 0; it returns 0 without reading or writing memory.
- **Overlap is a defined safe move (memmove semantics).** If the destination
  base byte address is greater than the source base address the loop copies
  backward; otherwise it copies forward. Same-address ranges, partially
  overlapping ranges and adjacent ranges are all defined. There is no API
  holding two mutable views: the source is used read-only, even if its static
  type is `[]mut u8`.
- The lowering uses ordinary IR (load/store/binop/branch) and no heap or hidden
  pointer value. Index and range syntax keep their existing trap contract:
  out-of-range `s[i]` / `s[lo..hi]` exits 1 with the defined diagnostic,
  while `slice_copy` returns the negative errors above.

### 1.1 slice_overlaps contract

`slice_overlaps(a, b) i64`

- Both operands must be byte views (`[]u8`, `[]mut u8` downgraded for the
  read) or fixed `[N]u8` arrays; other element types, strings, pointers and
  integers are compile-time errors. Operands evaluate once, left to right.
- The result is 1 when the half-open byte address ranges
  `[base, base + len)` intersect and 0 otherwise. Empty slices overlap
  nothing (including two empty slices or an empty slice at the same base as a
  non-empty range).
- It reads no memory and only inspects slice descriptors/lengths, so it is a
  safe builtin with no hidden allocation or pointer exposure. Its IR lowering
  uses ordinary arithmetic/branches (no new IR instruction).

## 2. Migration scope

`slice_copy` and the safe descriptor-only `slice_overlaps` predicate are implemented. Value records remain at their existing 32-byte limit; no byte-array handle, raw pointer storage, or new typing layer is added.

## 3. Phase 2 direction: view lifetimes and loans (not implemented)

The value system already binds length to view, and `slice_copy` now defines
range and overlap behaviour. The remaining missing guarantee is storage
lifetime/aliasing across function boundaries.

### 3.1 Lifetime origins to associate

Give every view an origin: `static` for string literals/read-only data; a
local owner token for a `[N]T` array or `alloc`; a caller token for a view
parameter; and an explicit return origin naming which parameter(s) a view
result may borrow. Conceptually `fn tail(a: []'a T) []'a T`.

### 3.2 Rules and examples

- **Local mutable borrow, one call:**
  ```zincar
  fn fill(dst: []mut u8, v: u8) { /* writes dst */ }
  fn main() i64 { var b: [4]u8 = []; fill(view_mut(b)[1..3], 7); return b[1]; }
  ```
  The mutable loan of `b` ends at the call; another view cannot be used to
  read or write `b` while it is live.
- **Returning a caller-owned subview (accepted):**
  ```zincar
  fn tail(a: []u8) []u8 { return a[1..len(a)]; } // result origin = a
  ```
  The caller must keep its owner alive while the result is used.
- **Local storage escape (rejected):**
  ```zincar
  fn leak() []u8 { var local: [4]u8 = []; return local[0..2]; }
  ```
  The local storage token dies at `}`; returning any view derived from it
  (including a `view_mut` or a view passed through a call that borrows it) is
  rejected.
- **Overlapping mutable borrows (rejected):**
  ```zincar
  var b: [8]u8 = [];
  let x: []mut u8 = view_mut(b)[0..4];
  let y: []mut u8 = view_mut(b)[4..8]; // rejected once x's loan is live
  ```
  A second mutable loan overlapping a live loan is rejected; a read-only view
  overlapping a live mutable loan is also rejected. `slice_copy` exists now
  because it only keeps a readable source view and defines overlap itself.
- **Not supported initially:** general lifetime polymorphism/closures,
  heap/GC ownership, mutation through an arbitrary struct field, pointer
  provenance recovered from integers/C ABI, and automatically exposing two
  mutable subslices without a proven disjoint split.

### 3.3 Suggested increments

1. Local loan table for `[N]T` owners and `alloc` storage, rejecting
   overlapping mutable loans and escaping local views.
2. Call-boundary origin propagation for view parameters/results.
3. Borrowed mutable state (for value records or buffers) so callers no longer
   copy a whole state record per call. The first conservative call-site
   version for named local record owners is specified in
   [v0.md §3.27](v0.md#327-call-site-mutable-borrow-of-record-values-first-version)
   and [mutable-borrow.md](mutable-borrow.md); general view origins, lifetimes
   and field-level/returned borrows remain design only.

C ABI, syscalls, raw memory (`alloc`, `get*`/`put*`, `ptr`, `*T`) and the
compiler/runtime remain explicit `unsafe` boundaries.
