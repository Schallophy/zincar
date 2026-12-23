# Zincar memory-safety guarantee boundary

This document states what checked Zincar code guarantees today, what remains
explicitly `unsafe` or conventional, and which patterns are recommended. It is
an honest boundary, not a claim of Rust-style lifetimes or a sandbox.

## 1. Modes

`zincar` builds check programs by default. `--safe` selects the same checked
mode explicitly, and `--raw` selects the legacy unchecked mode for compiler,
runtime and low-level sources. Default and `--safe` builds share cache entries
and produce the same IR and machine code; `--raw` is a separate, unchecked
product. Checking only decides whether a source is accepted and does not add a
runtime sandbox around code that was accepted.

## 2. What checked safe code guarantees

### Typed storage, bounds and views

- Fixed arrays `[N]T`, read-only views `readonly T[]` and writable views `T[]` keep
  their length with the value. Indexing and ranges are checked at runtime and
  trap with a defined diagnostic and exit status 1 instead of reading or writing
  outside the storage. Empty ranges are valid and index nothing.
- A `T[]` view cannot be created from read-only storage: only a writable `var`
  fixed array, writable view, writable range, or `alloc` in unsafe code yields a
  writable view. A `let` array, string literal or read-only view yields only
  `readonly T[]`. Downgrading `T[]` to `readonly T[]` is allowed, upgrading back
  is not; freezing or reinterpreting a read-only source is not a safe conversion,
  even inside `unsafe`.
- `slice_copy` validates all five operands before copying, defines overlap as a
  memmove, and returns `-22`/`-34` on invalid arguments without modifying the
  destination. `slice_overlaps` is a descriptor-only predicate and reads no
  memory. `read_view`/`write_view` accept only the documented byte-view
  directions and handle empty views without a syscall.
- Fixed arrays are local frame storage, not copyable values; value records copy
  scalars and nested records only and cannot contain addresses, slices or raw
  pointers. Compact integer conversions follow the lossless-only contract in
  `spec/v0.md` §3.23; `trunc_*` keeps low bits and `checked_*` returns
  `Option<T>` without trapping.

### The raw boundary

In checked code the following require an explicit `unsafe` block, an `unsafe
fn` body, or an `unsafe module` declaration: `alloc`, `get8`/`get64`,
`put8`/`put64`, `ptr`, raw-pointer indexing and member access, integer-to-
pointer reinterpretation, raw buffer syscalls, calls to `unsafe fn` functions
(including the conventional raw `zcr_*` namespace), and C imports. `*T` and
`[N]T` parameters are rejected in safe function signatures; a safe interface
uses values, owners, handles or `readonly T[]` views. A safe function also cannot return
a fixed array. An `unsafe module` currently makes every function in that file an
`unsafe fn` with both raw body authority and an unsafe caller contract.

### Frame escape and view returns

- Local `alloc(N)` storage, local arrays and `[N]T` storage live until the
  current function returns. Checked returns and global scalar stores reject
  addresses traced to that frame: slices, pointers, `str`, raw integer
  addresses, enum payloads, and call results with an address-like or enum
  result when an address-bearing argument is tainted.
- The compiler marks a local binding when it may point into the frame. The
  mark follows direct allocation, local arrays, aliases, assignments,
  arithmetic, `ptr`, subslices, enum construction/destruction, and checked calls.
  It is monotone and flow-insensitive: once a local is marked it stays marked
  for that function, including assignments that could only happen on a later
  loop iteration. Loop bodies are scanned to a fixed point before lowering, so
  loop-carried copies are handled (for example `y = x; x = alloc(8);` in a
  loop). This can conservatively reject a local that is overwritten with
  external storage before the return; it never moves an address into a more
  permissive origin.
- For local arrays and slices with address-bearing elements, and direct
  pointer-root struct fields, checked code also carries a content mark when a
  frame-derived value is stored through an indexed or member store. Reading
  such an element/field is treated as frame-derived. The mark is propagated
  through slice bindings and calls with address-like results. Writes through a
  separately bound alias view or through arbitrary pointer/memory indirection
  are not tracked (see §3).
- Returning a `readonly T[]`/`T[]` view additionally requires a statically proven
  caller or static origin: `null`, a string literal, a caller view parameter, an
  immutable alias/subrange of those, or a checked call whose address-bearing
  arguments are also proven. Mutable descriptors and views read through fields
  do not supply a proof. Known frame-backed view returns are rejected even
  without `--safe` and inside `unsafe`.
- An explicit `return` inside `unsafe` may return raw pointers or raw integer
  addresses derived from the current frame. That is an intentional escape
  hatch: `unsafe` is the point where the programmer takes responsibility for
  the raw value. Slice-value provenance checks still apply to view returns.

### Owned and call-scoped resources

- `owned_bytes`, `Text` (and snapshot/byte-value forms) are opaque local owners:
  ordinary syntax cannot copy, rebind, pass by value, inspect or turn them into
  a raw pointer. Cleanup runs in reverse declaration order after user `defer`
  statements on normal and checked `?` early returns; a returned owner transfers
  its mapping to the caller and is not freed by the callee. Operations report
  failure without publishing partial bytes (`-34`, `-84` or the allocator
  error), and use after release is a compile error.
- `file_open_read`/`file_open_truncate`/`file_open_append` create local `File`
  owners. Use after close, double close, failed-open misuse and escaping the
  owner are compile or runtime-defined errors; checked close consumes the owner
  even when the OS reports an error. Cleanup preserves earlier errors and user
  defers run first.
- Call-scoped mutable borrows (`mut Record`, `mut owned_bytes`, `mut File(...)`,
  `mut` reborrows), read-only `Text` parameters, `scoped readonly u8[]` byte views and
  `scoped Input` are loans for one direct checked call. They cannot be copied,
  stored, returned, captured by `defer`, passed to unsafe/generic/FFI/indirect
  calls, or overlapped by an access to the same owner in a later argument.
  Scoped byte views and `argv_view`/`str_view` cannot extract `ptr`, escape to
  ordinary slices or outlive the call. A caller regains the owner after the
  call and its cleanup complete.

### Caller-owned library handles

`lib/region.zcr`, `vec.zcr`, `map.zcr`, `strbuf.zcr` and `writer.zcr` use a
caller-owned `u8[]` (or `i64[]`) block with a checked header. Operations
revalidate lengths, capacities, cursors, prefix counts and record bounds before
touching memory; malformed headers trap instead of wrapping or addressing out of
bounds. `strbuf` validates the terminating NUL on finish, `map` rejects
overflowing live/tombstone counts and reuses tombstones without losing the live
count, `writer` rejects overlapping source bytes, and `path_join` rejects null
inputs and overlapping destination/source bytes.

These handles are intentionally not opaque types. Because the header and data
share the caller's slice, safe code can still index the handle and corrupt its
bytes. Revalidation keeps range arithmetic bounded, but cannot make every
corrupted payload meaningful: for example, `map` stores borrowed key pointers,
so a corrupted key slot pointing outside valid string storage is not
distinguishable from a real key. Treat a handle as a unique owner that is not
mutated through another view; use the opaque owners in §4 when that protection
is needed.

## 3. What remains convention or unsupported

- **No general lifetime or borrow checker.** Views may alias; a mutable view can
  overlap another view; `region_reset` does not invalidate old slices; local
  arrays live until function return only by the frame rules above. Use disjoint
  ranges and call-scoped borrows carefully.
- **No frame-escape proof through memory or opaque scalars.** Addresses stored
  and loaded through `get64`/`put64`, raw `*Struct` aliases, `memcpy`-like
  patterns, unknown memory, `unsafe` returns, C/FFI values, or scalar values
  returned by a call whose static result is an ordinary integer are not traced.
  Only direct locals, monotone assignments (including loop closures), local
  array/slice elements and direct pointer-root fields covered above are
  tracked.
- **`unsafe`, `unsafe module` and `--raw` are trusted code.** Once inside them,
  the programmer must keep pointers valid, aligned as required, initialized,
  non-null where dereferenced, and in bounds. Raw `*T` indexing, `get*`/`put*`,
  `ptr` arithmetic, integer/pointer reinterprets and raw syscalls remain
  unchecked. C ABI pointers are borrowed from the foreign caller; C exports do
  not gain a checked view lifetime.
- **Arithmetic UB remains outside the memory-safety guarantee.** Ordinary `/`
  and `%` do not insert zero-divisor or `MIN / -1` checks (the spec defines
  those as undefined and backends may trap); compound assignment traps
  explicitly. Use `lib/checked_int.zcr` or range checks when overflow or
  division safety matters. Out-of-range shift counts and raw address arithmetic
  are conventions of the target.
- **No heap, GC, reference counting or thread safety.** Storage is stack/frame
  memory, the caller's fixed region, or explicitly managed OS mappings
  (`owned_bytes`, path lists, files); `std.process`/FFI can share memory across
  processes or threads without a compiler data-race guarantee.
- **Trap and process termination do not run cleanup.** Automatic owner cleanup
  is a normal/`?`-return mechanism, not an unwinding runtime. `panic`, trap
  diagnostics, `sys_exit` and signals may leave resources behind.
- **Standard-library internals use `unsafe`.** The checked boundary is the
  library API contract: functions that expose handles assume the handle was
  produced by the matching constructor or initialization path and not corrupted
  into invalid internal pointers. A passing safety corpus is evidence, not a
  proof.

## 4. Recommended safe patterns

- Prefer values, fixed `[N]T` arrays and `readonly T[]` views. Use `slice_copy` for
  checked range copies (it defines overlap), check capacities before loops, and
  use `checked_*`/`lib/checked_int.zcr` for arithmetic that may overflow.
- Prefer opaque `owned_bytes`/`Text` for dynamic byte or UTF-8 data that must
  survive a call or failure, and `File` owners for local file lifetimes. Bind
  owners with `let name = ...` before user `defer`s and let automatic cleanup or
  an explicit direct close consume them once.
- Keep region-backed storage in a long-lived owner (often `main`), create
  `vec`/`map`/`strbuf`/`writer` handles from one region, and never keep a
  `strbuf_finish` string or `map_key_at` key across an append/reset/release
  unless the backing storage is unchanged. Treat a handle as non-copyable.
- Pass mutable state to helpers with a direct call-scoped borrow
  (`helper(mut owner, ...)`) instead of copying or returning a borrow. Return
  owned results directly (`return value;`) or through the documented
  `Result<Text,E>`/owned-byte result forms.
- Keep `unsafe` blocks small, state their preconditions (valid pointer, length,
  alignment, lifetime, exclusive access), and never forge a raw handle or cast
  an integer to `*T` outside that boundary. For C APIs, document and validate
  the foreign pointer/length contract on the Zincar side.

## 5. Where this is tested

The checked-subset and frame rules are exercised by `tests/safe.zcr`,
`tests/array_ownership.py`, `tests/safe_buffer.py`, `tests/borrow.py` and the
core acceptance inventory (`tests/core_acceptance.py`). Owner, scoped-loan and
file lifecycle behavior is covered by `tests/owned_bytes.py`,
`tests/scoped_bytes.py`, `tests/text_value.py`, `tests/owned_file.py`,
`tests/owned_file_write.py` and `tests/file_borrow.py`. Caller-owned handle
revalidation and adversarial corrupt-handle traps are covered by
`tests/data.zcr`; `tests/writer.zcr`, `tests/io.zcr` and `tests/path_bytes.py`
cover the corresponding library boundaries.
