# safe allocation / region — comparing the routes and a minimal prototype

> This document describes the fixed-region experiments. The live toolchain
> now also exposes a trusted anonymous mapping pair to library code; see
> [the builtin contract](v0.md#311-builtin-functions) and
> [growable path lists](stdlib.md#growable-path-lists-libpathlistzcr).

> Status: **library prototype**. The design comparisons below describe the original experiment.
> Current verification: run `python3 tools/bootstrap.py`, then
> `./bin/zincar run experiments/safe_alloc/run.zcr --raw` and `./bin/zincar test safe`.
> The current compiler supports fixed arrays with constant-expression bounds (§3.15).
> This removes the need for a raw allocation in the caller.

## 0. Conclusion first

Pick **B: an explicit region/arena, but implemented purely as a library first**.

- Zero IR / zero ABI / zero backend changes; the `--safe` product is byte-identical to the default mode.
- Runtime-length allocation, bounds checks, and dynamic array push/index can all be expressed in safe code.
- The caller owns the storage: `let raw: [REGION_HDR + CAP]u8 = [];`. The header is not part of the usable capacity.
- The cost: lifetimes and aliasing still rely on convention; the handle is `u8[]`, and safe code can corrupt the header;
  only byte slices can be allocated, not typed arrays like `readonly Node[]`/`readonly i64[]`.

Not A (runtime `alloc(n)` + `free`): v0's `alloca` is a **compile-time constant + function frame**,
and the backend fixes `rsp` for the whole frame; a dynamic stack would overturn value-slot addressing, and heap allocation needs syscalls outside the whitelist.
Not C (value-semantics Vec/Map): v0 has no struct by value and no generics; the cost is changing the language.

## 1. Constraints when the prototype was designed

| Fact | Source |
|---|---|
| The n of `alloc(n)` must be a literal/constant; it lowers to an `alloca` immediate and lands in the function frame | `spec/v0.md §3.9`; `alloc_size` (1261) and `emit_alloca` (961) in `compiler/codegen.zcr` |
| The backend computes all the allocas once on entry; `rsp` is constant inside the function; the same alloca in a loop reuses the same address | `calc_extra` (374) and the comment (371) in `compiler/backend.zcr` |
| Contents are uninitialized; they die when the function returns; there is no `free` | `spec/v0.md §3.9`; `ir/README.md` (124) |
| A slice is two i64s, `(ptr,len)`; indexing/ranges are checked at runtime; elements are only 1/8 bytes; there is no view of struct elements | `spec/v0.md §3.18` |
| `--safe` forbids alloc/get*/put*/ptr/sys_*/`*T` indexing/member access/integer→pointer/calling an unsafe fn | `spec/v0.md §3.21`; `tests/safe.sh` |
| `--safe` **does not check the types of call arguments**: `fn take(p: *u8)` can be called as `take(5)` | measured in this round, see §7.4 |
| The syscall whitelist is a closed set: read/write/open/close/exit; there is no mmap/brk | `spec/v0.md §3.11` |
| There are no global variables; the `.data` section lives in the same R+X segment and cannot serve as a writable heap | `spec/v0.md §4`; `asm0/README.md` |
| A struct can only be accessed through `*Struct`; there are no by-value fields and no array fields | `spec/v0.md §3.16` |

So what "safe allocation" really has to solve is not "how to get yet another block of memory", but:

1. the length is only known at runtime;
2. every block taken checks the remaining capacity, and failure is a diagnostic rather than an out-of-bounds write;
3. the block taken can be used from safe code (slicing, indexing, passing, returning).

## 2. Three routes

### A. Runtime `alloc(n)` + explicit `free`

**Semantics**: `alloc(n)` takes n bytes from the heap and returns `u8[]` or `*u8` in unsafe code; `free(p)` gives it back.
The length travels with the value, and safe code only uses slices; after free, old slices dangle.

**Safety boundary**: alloc/free themselves must count as raw (otherwise safe code can create dangling pointers); so
every allocation site is still inside unsafe, only n becomes a runtime value. free needs new rules for double-free, use-after-free
and aliasing. The value of `--safe` is cancelled out by "every allocation is unsafe".

**Implementation cost**:

- IR: `Alloca` is an immediate (`ir/model.py` 158); a dynamic length either adds a 14th instruction
  `AllocaDyn`, or changes to the heap; the interpreter is frozen, and two implementations would diverge.
- Backend: `rsp` is fixed for the whole frame, and every value slot is `rsp + offset`. A dynamic stack has to save/restore `rsp`,
  and the addressing of arguments, return slots and sret all has to be recomputed; one variant each for x86-64/arm64.
- Heap: the whitelist has only five syscalls, no mmap/brk; there are no global variables / writable static area,
  so the allocator's state has nowhere to live.
- free: a slice has no "already freed" bit, so with an alias the next free is a double free.

**Performance**: bump allocation is fast, but a free list, fragmentation and metadata all need new code; the real cost is in the ABI.

**Conclusion: do not do it.** This is "changing the memory model", not a minimal prototype.

### B. region/arena (the choice here)

**Semantics**:

- The caller reserves the backing block in its own frame, with a fixed ceiling.
- `region_init(buf)` writes `used=0 / cap=len-HDR` into the block header and returns the handle.
- `region_alloc(r, n)`: n is a runtime value; it checks `0 <= n <= cap-used` and returns
  `r[HDR+used .. HDR+used+n]`, advancing the cursor; on failure it traps (exit 1 + stderr).
- `region_reset(r)` reclaims everything; there is no per-block free.
- Lifetime = the frame the backing block lives in; putting the arena in `main` lets slices be returned across functions.

**Safety boundary**: reserving a local array is safe; `region_*` and `vec_*` are ordinary
(safe) functions, whose inner `unsafe { ... }` is a small, greppable, bounded region. Safe code contains
no `alloc`, no `*T`, no pointer arithmetic.

**Implementation cost**:

- spec: just new library API documentation; the language semantics do not change.
- IR/backend: **zero changes**. Everything used already exists: `get64/put64`, slices, ranges, function calls.
- Interpreter: **zero changes** (the same source runs in the interpreter too, because it only uses existing instructions).
- Frontend: **zero changes**; the `--safe` check does not need to move either.
- Code: `lib/region.zcr` is about 100 lines, `lib/vec.zcr` about 110 lines.

**Performance**: allocation is O(1) (one addition plus a few comparisons), with no syscalls; the index check is the same as for existing
slices; blocks are not individually reclaimed, so repeated allocation in a long loop fills the arena (reset is the only way out). include is textual
expansion with no DCE, so it is split into two files, region and vec, brought in on demand.

**Conclusion: pick it as the prototype.** It decouples "capability" from "language/ABI change": first validate the semantics,
then decide whether it is worth touching the compiler for lifetimes/typed allocation.

### C. Value-semantics growable containers (a Vec/Map sketch)

**Semantics**: `Vec<T>` is a growable array passed and returned by value, `Map<K,V>` likewise;
`push` grows automatically, out-of-bounds and empty have defined behavior; Option/Result can come along.

**Safety boundary**: entirely safe, no handle aliasing; the container manages its own capacity.

**Implementation cost**:

- Needs struct by value (v0 explicitly does not do this), array fields (not done), generics (none),
  and dynamic memory (same as A).
- IR/ABI must be able to pass/return aggregates of variable size; both the backend and the interpreter have to change; the Python reference implementation
  is frozen, so the two implementations cannot be differentially compared.
- A Map also needs hashing, iteration order and a growth policy — all new semantics.

**Performance**: the rules for copying/moving by value are undecided, so doing it first would only yield "a pointer that looks like a Vec".

**Conclusion: not in v0.** This round's `vec_*` is one layer of API on top of B, not C; it has no value semantics
and no automatic growth.

## 3. Prototype API and semantics

### 3.1 Shape of use

```c
include "../../lib/region.zcr";

fn main() i64 {
    let raw: [REGION_HDR + 131072]u8 = [];  // 131072 usable bytes, plus the header
    let r = region_init(raw);

    let n = read_len();               // runtime length
    let s = region_alloc(r, n);       // checks the remaining capacity; traps on failure
    s[0] = 65;                        // ordinary slice operation
    return len(s);
}
```

### 3.2 `lib/region.zcr`

| API | Semantics | On failure |
|---|---|---|
| `region_init(buf: u8[]) u8[]` | validates `len>=32`, writes `used=0`, `cap=len-32`; returns buf as the handle | trap |
| `region_alloc(r: u8[], n: i64) u8[]` | runtime n; checks `n>=0`, that `used/cap` are sane and `cap-used>=n`; advances the cursor; returns a view | trap |
| `region_used(r) i64` | bytes used | trap |
| `region_capacity(r) i64` | bytes available (`len-32`) | trap |
| `region_remaining(r) i64` | remaining | trap |
| `region_reset(r)` | `used=0`; old slices are not invalidated | trap |

Header layout (32 bytes): `+0 used`, `+8 cap`, `+16..31` reserved (alignment). User data starts at
`+32`. Every check first validates `len(r) >= 32`, so a null slice or a short slice never dereferences
address 0.

Failures all take the existing out-of-range path: write `<file>:<line>: slice out of range` (or
`index out of bounds`) to stderr and exit with 1. **There is no silent out-of-bounds.**

### 3.3 `lib/vec.zcr` (built on region)

| API | Semantics |
|---|---|
| `vec_new(r, cap) u8[]` | cuts `32 + cap*8` bytes out of the region; returns the whole block view as the handle |
| `vec_push(v, x) i64` | appends an i64, returns the index; traps when full or on a bad handle |
| `vec_get(v, i) i64` | read; traps when out of bounds |
| `vec_set(v, i, x)` | write; traps when out of bounds |
| `vec_len(v) / vec_capacity(v) i64` | reads the header |

Every `vec_*` revalidates `cap <= (len(v)-32)/8` from `len(v)`, so even if safe code
corrupts the header, a write never goes past the end of `v`. The handle is not an opaque type, see §7.3

### 3.4 Lifetime model

- A region is **frame memory**; there is no separate free; `reset` merely zeroes the cursor.
- Slices cut from it are valid until the frame the region lives in returns; after that they all dangle.
- Passing across functions (`fn upper(rg, src) readonly u8[]`) and returning (`return r[a..b]`) both work,
  provided the region is held by the caller.
- You cannot hide `alloc` inside `region_new`: as soon as that function's frame returns, the backing block is gone.
  Use a fixed-size array in the owner instead.

## 4. safe / unsafe boundary rules

**Safe code may:**

- `region_init/alloc/reset/used/capacity/remaining`, `vec_*`;
- slice indexing, ranges, `len`, `[N]T` indexing, assignment/copy, pure arithmetic, calling safe functions;
- pass regions and slices as arguments, return them, store them in slice fields.

**Must go inside `unsafe`:**

- raw `alloc` (not needed for the fixed backing arrays shown here);
- `sys_read/sys_write/sys_open` (I/O takes raw addresses);
- `ptr`, `get*/put*`, `*T` indexing, struct member access, integer↔pointer;
- any call to an `unsafe fn`.

**The unsafe sites inside the library** (greppable, about a dozen, all in `lib/region.zcr` /
`lib/vec.zcr`):

- reading and writing the 32-byte header, advancing the cursor;
- `put64/get64(ptr(v) + ...)` to read and write Vec data;
- `ptr(buf)` to get the handle's address.

**What the library does not guarantee** (this must go into the docs; do not pretend to be safe):

1. Frame escape: the current compiler rejects direct and tracked aliases in safe code, but this is not a full lifetime proof.
2. After a reset, old slices are still readable and writable = aliasing; there is no generation.
3. The handle can be indexed by safe code, so the header gets corrupted; the result is data corruption, not an out-of-bounds access.
4. Passing a read-only string as `readonly u8[]` to `region_init/alloc` tries to write the read-only segment → SIGSEGV.
   This is a gap in the existing slice model, not something region introduces.
5. The offset returned by `region_alloc` is not guaranteed to be 8-byte aligned; to store a struct/`i64` you must align it yourself.

## 5. Examples and verification

Three minimal programs (`experiments/safe_alloc/`):

| Example | Demonstrates | Input | Output / exit |
|---|---|---|---|
| `region_input.zcr` | allocation by input length: read into a ceiling-sized buffer first, then cut and copy a block of the real n | `hello, region\n` | echoed as-is, exit 0 |
| `region_vec.zcr` | a Vec with runtime capacity: `push` the squares, `vec_get` to sum them | `abc\n` | `4 14\n`, exit 0 |
| `region_lifetime.zcr` | lifetime across functions: `upper(rg, src)` allocates in the region and returns a slice | `abc xyz\n` | `ABC XYZ\n`, exit 0 |

The programs perform one read of up to 65,536 bytes. The echo and uppercase
programs must be able to hold the entire input and an equally long result.
The old 131,072-byte backing block lost the last 32 bytes to the header, so
inputs above 65,504 bytes could trap. They now use
`[REGION_HDR + 2 * INPUT_CAP]u8`. The vector reserves space for both headers
and a full array of i64s; on EOF it keeps one available slot and prints `0 0`.

The runner covers the three ordinary inputs above, both 64 KiB outputs, empty
vector input, a one-byte overflow (33 requested with 32 available), and equality
of safe and raw assembly for all three programs: **10 checks**.

The safety check decides whether a program compiles; it does not change its generated instructions.

**Not verified**: x86-64 (the host is arm64 only); only one host target was exercised. A pure-library implementation is theoretically
backend-independent, but it needs one `--target=macos-x86_64` compile/run to confirm.

## 6. What this means for `experiments/real-project/zjq`

zjq's hand-written arena today (`new_node`: `p.used + NODE_SIZE > len(p.arena)`,
`ptr(p.arena)+u`) is exactly the part region is meant to replace:

- `new_node`'s remaining-capacity check becomes `region_alloc`, and part of the E_OOM branch can go;
- `parser.src = src[0..n]` is already a runtime slice; region does not change it;
- the output buffer and the dynamic key/value list can use `vec_*`;
- **but node allocation still has to be unsafe**: `let n: *Node = ptr(block) + off` is a reinterpretation of an integer/byte
  as `*Node`, and `readonly Node[]` does not exist. Region only solves "byte block + remaining capacity", not "typed allocation".
- Map, Option/Result, and growing beyond CAP with the input length are still missing.
So region can take zjq's unsafe from "once per node" to "still once per node"; the real

gain is **unified checks and converging error paths**; to get rid of the node casts you need a typed region or a
value-semantics array (C).
## 7. Blockers

### 7.1 Lifetime / frame escape (the highest priority)

A slice returned by `region_alloc` has the lifetime of its backing storage.
`--safe` checks returns with a statically traceable origin in the current frame. The check
covers direct local addresses as well as slices, including calls with address-like results
that receive a local allocation, loop-carried assignments (fixed point) and indexed/member
content marks for local arrays/slices and direct pointer-root fields. See the language
specification and [`spec/memory-safety.md`](memory-safety.md) for the exact limits.

**Measured in this repository's own tool:** an early version of `tools/mkexe.zcr` had a helper
allocate 40 bytes in its own frame and return the raw include-closure state address. The next
call reused the frame, and the driver incorrectly skipped a rebuild. The state now lives in
`main`. In `--safe` code, returning a local address after leaving the allocation's `unsafe`
block now produces a diagnostic.

### 7.2 reset / aliasing / use-after-free

After `region_reset` the old slices are still readable and writable; there is no generation/epoch. A slice is two words;

adding an epoch makes it three words, and the ABI has to move. For now it can only go into the API docs.
### 7.3 The handle is not opaque

The handle is just `u8[]`. Safe code can do `r[0] = ...` to change the header, and can pass any slice to

`region_alloc`/`vec_push`. Every operation revalidates header lengths/capacities/prefix counts
and corrupted arithmetic traps, so it never writes out of bounds; corrupted payload semantics
(such as a `map` borrowed-key pointer) remain the caller's responsibility, and a read-only
literal passed as mutable storage is rejected by the compiler or faults if forced via raw memory.
To fix this properly you need a real `region` type or a struct by value; both touch the parser /

type encoding / both implementations. The other direction is to make the handle a `*Region`, but see 7.4.
### 7.4 `--safe` does not check argument types at the call site

Measured:

```c
fn take(p: *u8) i64 { return 1; }
fn main() i64 { return take(5); }     // --safe accepts it
```

So any safe API whose handle is a `*T` can be faked with an integer, and the first dereference segfaults.

This is also why this prototype insists on a `u8[]` handle: a slice parameter only accepts a real slice or `0`, and `0` is
rejected at the library entry by `len < HDR`. Until the call-site check is fixed, `*Region`/`*Vec` cannot count as safe.
### 7.5 Typed allocation / alignment

`region_alloc` only hands out byte slices. Views of struct elements are not supported, and `readonly i64[]` cannot be built from `alloc`

(`spec/v0.md §3.18`), so a dynamic array of structs can only be:
- done with i64 APIs like `vec_get/vec_set` (this prototype); or

- converted in unsafe with `ptr(block)+off` to `*Node` (zjq's status quo).
Also, `region_alloc` does not guarantee 8-byte alignment; storing a node needs `region_alloc8` or for the caller

to align it. Without generics, writing one API per element type is feasible but bloats.
### 7.6 No heap / no free / no growth past CAP

The region's capacity is a compile-time constant (the ceiling of `alloc`), and when it is full you can only trap/reset. Real

growth on demand needs a heap: mmap/brk are not among the five syscalls, and they would bring nondeterministic failures and fragmentation. zjq's
8 MiB arena is already today's ceiling; region does not change that.
### 7.7 The caller still owns the backing storage

`region_init` must receive writable storage that outlives the returned handle.
A zero-initialized local array gives the caller this storage without raw allocation.
It is still frame memory, not a heap, and a helper cannot return its own backing block.

### 7.8 Performance and code size

No benchmarks were run (as this task requires). Qualitatively: allocation is O(1), with a few extra comparisons per allocation/read-write;

no syscalls; `include` is textual expansion with no DCE, hence the split into two files, region and vec, so a program
that does not use Vec does not pay for Vec's code. Repeated allocation in a long loop does not reuse anything, so a periodic reset is required.
## 8. Merge recommendations

**Can be merged right away (no language change):**

1. `lib/region.zcr`, `lib/vec.zcr`: as optional facilities of the safe library; whoever includes them pays for them.

2. The three examples in `experiments/safe_alloc/` plus `run.zcr`: as prototype evidence.
3. This page; add one line pointing here in the "further goals" of `spec/v0.md §3.21` and the
   "next step" of `spec/memory-model.md`.
   "next step" of \x01spec/memory-model.md\x01.
4. If accepted, hook `experiments/safe_alloc/run.zcr` up as its own test suite.
   **Do not** put the examples in `examples/*.zcr`: those are swept by the golden IR/hash tests in full,
   so every change to the library would force the goldens to be recomputed.

**Small fixes to do first before merging:**

- Add the call-site argument type check for `--safe` (§7.4). This is a hole in the current boundary, unrelated to region,
  but it decides whether the next step can use a `*Region` handle.
- Add an 8-byte-aligned variant of `region_alloc`, or state explicitly that "only byte alignment is guaranteed", so zjq
  does not trip over an unaligned load on day one.

**Not doing for now:**

- Runtime `alloc(n)` + `free`: IR/backend/interpreter/ABI all move, and there are no syscalls for a heap.
- A frontend `region(cap)` builtin / a new `region` type: wait until the Python reference implementation's strategy is settled.
- Value-semantics Vec/Map: needs struct by value + generics + dynamic memory, which is a different tier.

**Two choices for the next step (by zjq's real pain point):**

- If the pain point is "input/output buffers, temporary byte blocks": region is enough, keep using the library.
- If the pain point is "AST nodes/Map": a typed arena (`region_alloc<T>` or a value-semantics array)
  is the next step; region's byte API is only the foundation.

## 9. Reproduction

```sh
bin/zincar run experiments/safe_alloc/run.zcr --raw
bin/zincar test safe

# look at a single example
B=.build/bootstrap/macos-aarch64/zincar1
$B experiments/safe_alloc/region_input.zcr --safe --target=macos-aarch64 > /tmp/x.s
```

This prototype did not change `compiler/`, `rt/`, `ir/`, `asm0/`, `spec/v0.md`, and did not touch the main repository.
