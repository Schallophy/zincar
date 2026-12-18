# Compiler-private prepared Text storage

`compiler/text_storage.zcr` is the independently compiled staging module
for the prepared mapping protocol. Production codegen does not import it:
the narrow prototype described below emits the matching private layout
directly. Existing descriptors, allocations, and return ABI are unchanged;
public `text_swap_bytes` still adopts an ordinary raw buffer without allocating.

The candidate slot uses four words: payload pointer, length, capacity, and
limit. Only a nonempty prepared allocation uses a negative capacity encoding
and a 16-byte prefix with the reference count and mapped size. The pointer
still denotes payload. Raw slots have nonnegative capacity and no header.
Swap moves the capacity encoding together with the pointer and length,
preserving each slot's limit. Retain does not allocate; nonempty raw owners
cannot be retained. Preparation is explicit and fallible. Allocation failure
leaves content, descriptor, and reference count unchanged. The last release
unmaps the original base and requested size.

These routines accept trusted, disjoint compiler-owned slots. Prepared owners
are single-threaded, and counters are non-atomic. The swap is for unique
storage only and expects its caller to have validated incoming UTF-8.

## Validation

Run `python3 -I -B tests/text_storage.py` with a source-built Linux x86-64
compiler and assembler. The fixture passes a raw UTF-8 line to a producer,
prepares it once, retains a snapshot for a consumer, and detaches before
reusing the producer buffer. It checks embedded NUL/multibyte bytes, unique
prepared transfer, independent content, and OOM before both preparation and
detachment. Native and IR both execute in plain and optimized modes. The IR
host verifies allocation sizes, exact frees, zero allocations at retain and
swap, and no leaked mappings. A separate fixture covers the unchanged public
swap on the true legacy Text/bytes path.

At capacity 4096, raw requests 4096 and prepared requests 4112 bytes (two pages
on a 4096-byte-page system). Capacities 4095, 4096, 4097 and 16384 are exercised.
These sizes describe mapping requests and page rounding, not RSS.

## Production follow-up

Integrate only through a compiler-proven prepared path. All consumers that
can receive a prepared descriptor (including reserve, cleanup, returns, and
transfer) must classify it consistently, or the boundary must reject it.
Returning a prepared mapping to ordinary bytes needs an explicit disposition
rather than leaking the tag into ordinary capacity arithmetic. Add compiler
lowering and tests for prepare failure propagation, retention through
calls/cleanup, and mutation of shared values before exposing copy syntax.
Retain the existing zero-allocation raw adoption and four-word Text /
40-byte Result carrier.

## Narrow compiler prototype

The compiler now lowers the same private protocol directly to IR for a
direct-body `let copy = original` whose origin is a direct local
`let original = text(...)` in the same function. A subsequent snapshot of a
snapshot is likewise allowed. The original opt-in is found before emitting its
initial allocation; the copy itself is a retain, not a fallible late upgrade.
No public constructor takes a storage-mode argument, and no hidden allocation
takes place at the copy. Empty snapshots do not allocate. Appending validates
UTF-8 before growth/detach; a failed detach retains both old views.

Only existing nonescaping read-only loans cross a call boundary. The prototype
rejects copying a Text parameter, any function/Result-returned Text origin,
nested/mutable/annotated copy bindings, returning a prepared owner (including
Result payload), and raw swap of a prepared owner. No-copy constructors, raw
byte mappings, existing no-copy Text returns, and legacy swaps use their old
paths. There is no general copy, move, snapshot return, or mutable Text loan.

Linux runtime validation: `python3 -I -B tests/text_prepared_local.py`. This
runs public `zincar build` and binaries, plain and optimized, plus traced IR
for the same cases. It checks first allocation and within-capacity detach
(with deterministic injected OOM), unique reuse, reverse owner cleanup,
ordinary helper loans, early `?`/defer cleanup, and 4096 vs 4112-byte exact
mapping requests. The separately compiled staging module remains the test of
the general raw/prepared transition algorithm, not a linked runtime helper.
