# Language and container capability report

This report records the capability audit performed while beginning the
C-to-Zincar translator rewrite. The small, general improvements landed with
this report are listed first; larger language changes are design proposals
only and are not half-implemented.

## Landed general capabilities

- **Formatted owners.** `text_append(owner, f"...")` and
  `bytes_append(owner, f"...")` accept the same compile-time f-string templates
  as the `std.io` sinks (`spec/v0.md` §3.29). Placeholders are evaluated once
  left to right while the owner is borrowed, all validation/measurement happens
  before a single reserve/commit, and a rejected append leaves the owner
  unchanged. Formatting uses stack scratch and direct copies with no
  intermediate heap string; integer/bool/str builders require no `std.io`
  import. `f32`/`f64` placeholders use the existing canonical format kernels
  supplied by `use std.io` on supported float targets. This is the direct
  answer to the initial neutral-dump translator's "mutable formatted builder" gap
  (`translate/zcr/README.md` item 1); it lets source/diagnostic builders use
  `text_append(out, f"...")`/`bytes_append(out, f"...")` instead of
  `out_add`/`buf_add_i64` hand-rolled formatting.
- **Conditional expressions.** `true_value if condition else false_value`
  selects one typed scalar/`str`/pointer/view result, evaluates the condition
  once, and executes only the taken branch (`spec/v0.md` §3.30). Record, enum,
  fixed-array and float results are explicit diagnostics; runtime conditionals
  are not constant expressions or array bounds.
- **Length-carrying byte views.** `lib/bytes.zcr` adds checked, allocation-free
  helpers over `scoped readonly u8[]`: equality, lexical compare, prefix/suffix tests,
  byte and substring scans, trim offsets, C/Zincar-style quoted rendering and
  NUL-terminated copying into caller storage. They accept slices, arrays,
  literals, `Text` views and forwarded scoped parameters without exposing a
  returned view or new lifetime model. This addresses item 2 of the initial neutral-dump translator scope for lexer/token
  scanning and emitters; a full general `Bytes`/`Text` view with ordering/slice
  remains a larger language change.
- **Small container ergonomics.** `region_alloc_zero` returns a carved zeroed
  byte view with the existing region bounds/trap contract.
  `strbuf_append_bytes` appends a length-bearing byte slice (including embedded
  NUL), unlike the original NUL-terminated `str`-only append. These support
  item 3 of the initial neutral-dump translator scope at the fixed-capacity arena layer; a growable owned `Arena`
  and typed `Vec<T>` remain proposals below.
- **Compiler budget offset.** The new compiler code was offset by
  behavior-preserving whitespace compaction of `owned_bytes.zcr`,
  `generics.zcr`, `owned_file.zcr` and `propagate.zcr`; the capacity gate remains
  above its 10% source headroom floor. The IR-synthesis builder functions were
  split into smaller compiler-source stages so the regalloc spill guardrail
  still passes.

## Container audit

| Facility | Current contract | Useful for translator/tool? | Gap |
|---|---|---|---|
| `lib/vec.zcr` | fixed-capacity region-backed `i64` vector; invalid handle/index traps | node IDs, token offsets, small tables with known bound | no growth, no typed elements, no checked error returns |
| `lib/map.zcr` | fixed-capacity open-addressed `str -> i64`; borrowed NUL keys; tombstones; no resize | symbol table after interning names as NUL `str`, keyword/state lookup | no length key, no owned keys, no growth, no payload other than `i64`, corrupt-handle trap |
| `lib/region.zcr` | caller-owned fixed arena; `u8[]` handles; reset invalidates old views | arena allocation for AST/children/symbol scratch; zeroed slot allocation now available | no alignment control, no typed carving, caller must pre-size |
| `lib/strbuf.zcr` | bounded NUL-terminated builder; trap on overflow; now accepts byte slices | small fixed diagnostics/name construction | fixed capacity, trap semantics, not growable |
| `owned_bytes` / `Text` | safe growable byte/text owners with reserve/append/views/returns; new f-string append | source/emitter buffers, diagnostics, growing token/line storage | not first-class fields/collection elements; byte reads/writes are per-byte; no typed vec/map overlay |
| Array views `T[]` / `readonly T[]` | writable/read-only view with pointer+length, checked index/range, implicit array-to-view borrowing; scalar/`str` elements only | lexer/parser views and token spans | no struct/enum elements |
| Records | by-value structs ≤ 32 bytes with scalar/bool/eligible inline record fields | parser spans/results, small state records | pointer fields/slices excluded from values; no arrays/large state |
| Enums | immutable value with 0–2 scalar/str/pointer payloads; match/while-let | tokens, scan results, errors | cannot be field/slice/array element, nested payload or mutable payload record |
| Globals | scalar-only static initializers | order/error flags | no aggregates/late initialization |
| Generics | static functions over scalar/`str`/`T[]`/`readonly T[]` plus generic enums; no generic structs/containers | tiny helpers like first/option | no `Vec<T>`, `Map<K,V>`, or generic user structs |

## Design proposals (not landed in this PR)

### 1. Generic records and typed containers

Add monomorphized generic `struct` declarations whose fields are concrete for
each resolved type, using the existing closed scalar/record/enum domain rather
than a trait system:

```zincar
struct Pair<T> { first: T, second: T }
struct SliceOwner<T> { ... } // only if all fields are representable by value
```

A concrete instantiation computes layout and size once; no runtime type
metadata, dictionary or new ABI is needed. Generic containers can then be
expressed either as a standard layered module (`Vec<T>` around a growable
`owned_bytes`-like storage handle, with `get`/`push`/`len`) or as compiler
builtins only if the library form proves insufficient. Keep the first version
restricted to value-copyable `T` (fixed-width integers, `bool`, `str`,
eligible records/enums) and reject owning fields until ownership is part of the
type system. Required compiler work: generic struct symbol identity, layout
monomorphization, field access/copy/lowering, generic value parameters and
returns, and deterministic instantiation ordering.

### 2. General payload enums in fields and collections

Keep the existing fixed tag+payload layout, but allow enums as record fields,
array/slice elements, and nested payloads if the payload graph is finite and
each variant's padding is fixed. A view `readonly E[]` uses the enum's concrete byte
size as stride; indexing returns a value copy (read-only elements), and
A writable `T[]` view permits element replacement while preserving exhaustive `match`.
The compiler must generalize element width/stride logic beyond scalar widths,
copy all enum words on value store/return, and preserve the `--safe` frame
check for pointer-bearing payloads. Nested recursive enums need an explicit
pointer/owner boundary; otherwise they should be rejected as infinite size.

### 3. Struct and enum elements in arrays/slices

Extend `readonly T[]`/`[N]T` element support from scalar/`str` to closed value records
and enums: element width comes from the concrete record/enum size, indexing is
checked in element units, ranges preserve writable or read-only view capability, and writes copy
the complete value after evaluating the RHS. Pointer-based structs remain
unchanged. This would let parser/tool code keep token and AST-node arrays
directly in `[N]Token` or slices instead of parallel `i64` arrays. The main
risk is codegen/backend stride assumptions (many places currently derive width
from the low type-code nibble); a single `element_size` abstraction and
value-copy helper should replace ad-hoc width tables before enabling it.

### 4. Growable typed vectors and length-key maps on `owned_bytes`

Before adding compiler syntax, add a standard library layer that treats an
`owned_bytes` buffer as length-prefixed records (little-endian fixed-width
fields) for `u8/i8/.../i64/u64` values. A generic implementation would be much
cleaner after proposal 1. For maps, store length-carrying keys in a caller
region or in a side owned buffer, hash all key bytes (not up to NUL), and use
the same tombstone layout as `lib/map.zcr`; provide checked status returns
rather than trap-only handles, and explicitly document that keys must outlive
the map or be copied into its storage. Growing containers should return the
existing negative statuses (`-34` over limit/overflow, allocator errors) and
never publish a partial resize.

### 5. Record value and ownership limits

Keep the 32-byte by-value record limit in the near term: it bounds copy cost
and keeps the existing IR/ABI model simple. Larger state records should stay
`*Struct`/caller-owned or be split into small records. If translator fixtures
show a concrete need, raise the limit only with explicit stack/frame accounting
and tests for recursive/nested layouts; do not silently change the
record-value ABI. Likewise, owning `owned_bytes`/`Text` fields and collections
wait for a first-class ownership story rather than being approximated with
raw handles.
