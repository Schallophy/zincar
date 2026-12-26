# Language features derived from a JSON parser

> **Status: type annotations, fixed-size arrays and indexing, struct fields and local type inference have landed; global `var` is optional in this proposal.**
> What is recorded here is **where the requirements come from**, not a paper feature list.
>
> - Baseline (v0.2 spelling): [`experiments/json_v0.zcr`](../experiments/json_v0.zcr)
> - Current (`p[i]` indexing): [`experiments/json.zcr`](../experiments/json.zcr)
>
> The two have **byte-identical runtime statistics**; fixed-size arrays and indexing replaced the handshake's `get8(buf+i)` with
> `buf[i]`, so the IR is no longer identical (which is exactly what the sugar is for). The type-annotation guarantee that "annotations do not change the IR"
> is still pinned by the typed-fib case in `tests/front.sh`.

## 0. Why this program

`experiments/json.zcr` is the first target program that is neither the compiler itself nor a toy loop:

- recursive descent, dense branching, string scanning;
- value nodes have to be built into a tree in memory (not streamed validation);
- the input length varies, but `alloc` only takes compile-time constants, so it uses a fixed-capacity buffer + arena bump.

It happens to expose every language gap beyond "can self-host" in one go. Each item of friction below can be
traced to a specific line in the source; this is not a feature list pulled out of thin air.

## 1. Friction list

| # | Friction | Source evidence | Ideal spelling |
|---|---|---|---|
| 1 | **No indexing**, always `get8(buf + i)` | `get8(buf + i)` in `parse_string` / `stat` | `buf[i]` |
| 2 | **Nodes go by raw offset**; fields are a convention, not a type | `N_TAG/N_A/N_B/N_C`, 25 occurrences of `node + N_*` throughout | `node.tag` / `node.a` |
| 3 | **No notion of width**: the same `+i`, `get8` for bytes and `get64` for slots, a wrong pick is not reported | `buf` is a byte array, node slots are 8 bytes | `*u8` / `*i64`, `p[i]` picks the element width |
| 4 | **No struct / global variables**: position, bump pointer and accumulators all sit in `alloc(8)` cells, addresses passed down level by level | three cells `pos`/`bp`/`acc` in `main`; every `parse_*` carries `bp, aend, pos, buf, n` | `struct Parser { pos, buf, n, ... }`, or top-level `var` |
| 5 | **The parameter list hits the ABI limit** | `parse_lit(bp, aend, pos, buf, n, w, wl, tag)` = 8 parameters (exactly the register-argument limit) | one `Parser` context + a few parameters |
| 6 | **No array abstraction**: tree nodes hand-roll a singly linked `N_A`/`N_C` chain, length/capacity maintained by hand | the `last` pointer + `N_B` count in `parse_array` | `[N]T`, `push(v)` or `arr[i]` |
| 7 | **A string is an "address" without a length**: parsing tracks `start/len` itself and scans quotes and escapes itself | `put64(node + N_A, start)` / `N_B = len` in `parse_string` | `str`, or `*u8` + a length field (or a struct) |
| 8 | **Error handling returns `-1` up the stack**: every call site needs `if (x == 0 - 1)` | return-value checks in every `parse_*` | a sentinel is fine for now; no rush to Result/exceptions |
| 9 | **No `for` / `switch`**: the state machine is written `if (c == 123) … else if`, loops as `while (1)` | the character dispatch in `parse_value` | can wait (pure sugar) |

## 2. The minimal feature set this implies

In **dependency order**, not alphabetical. Each item is the precondition for the next:

### Type annotations (landed, v0.3)

- Placement: after the name in `let`/`var`, after a parameter name, after the parameter list `)` (return type).
- The closed set of type names is `i8 i16 i32 i64 u8 u16 u32 u64 bool`, optionally prefixed with `*` (up to 15 levels);
  an unknown type is a **syntax error**.
- **Implemented**: parsing, validation, recording (AST and AST dump); `experiments/json.zcr`
  already uses annotations, and its IR is byte-identical to `json_v0.zcr`.
- **Checked since the str work**: initializers, reassignments, struct-field/element stores, returns and
  arguments of typed parameters reject implicit string/non-string mixing; `unsafe { ... }` is the escape. General cross-type checks and width semantics
  still land later (`p[i]` with fixed-size arrays and indexing).

### Fixed-size arrays and indexing (landed, v0.3)

- `p[i]` reads, `p[i] = v` writes; the element width follows from `p`'s pointer/array type.
- `[N]T` parses as "an address of N Ts": the length takes part in the **compile-time bounds check** (trap) and is not allocated automatically.
- **Implemented**: indexed reads/writes for `*u8`/`*i64`/`[N]u8`/`[N]i64`; the JSON parser already uses
  `buf[i]` / `node[k]` (friction 1 eliminated, the width part of friction 3 eliminated).
- **Limits** (all written into `spec/v0.md §3.15`):
  - indexed scalar storage now supports 1-, 2-, 4- and 8-byte elements, including `i16/u16/i32/u32`;
  - local type inference applies; annotate an `alloc` result to specify the stride.
  - an array is still an address with no value semantics (you still need `alloc`; the length now takes part in the index check).
- Backend payoff: address = `p + i*width`, which paves the way for scaled-index addressing.

### Struct (landed, v0.3)

- `struct Node { tag, a, b, c: *Node }`, `struct P { pos, bp, aend, buf, n }`,
  `struct Stats { ... }`.
- **Implemented**: fields have names, member chains like `n.c.tag` are writable; offsets are computed by the compiler; the 5 parameters of
  `parse_*` fold into one `*P`; the statistics accumulators fold into `*Stats`.
- **Eliminates**: friction 2 (raw offsets), 4 (globals/context), 5 (parameter list at the ABI limit), 7 (fields
  by convention). The JSON parser now has no byte constants like `N_A/N_B/N_C`.
- **Limits** (see `spec/v0.md §3.16`): fields support base types, pointers and views `T[]`/`readonly T[]`
  (structs by value and array fields are not allowed); a struct must be declared before use
  (except the self-referencing `*Node`). (Since v0.4 slice fields are implemented, and local inference has landed too.)

### Global `var` (optional)

- Top-level mutable state. The JSON parser can do without it (carrying the context in a `struct` is enough),
  so it comes last, on demand.

## 3. Explicitly still not done

- `for` / `switch`: **landed in v0.4** (pure sugar, lowered to while/if and explicit jumps;
  see `spec/v0.md §3.19`). They did not solve any structural problem above; they only make the target program
  and the compiler source easier to write.
- generics, closures, exceptions, macros, modules, floats, VLAs: unrelated to the JSON parser,
  so the rule stays "on demand, and first ask whether the compiler itself needs it".

## 4. Acceptance and migration discipline

1. **Change the spec first** (`spec/v0.md` records one edition change), then change the code.
2. **Syntax ladder**: implement the new feature in `compiler/` with the old syntax → bootstrap one generation → confirm
   `seed1` can compile it → only then use the new syntax in `compiler/`.
3. **Every tier goes through**: golden expected output + `ir/interp.py` behavior comparison + A/B against the previous
   `zincar1` + `sh tools/bootstrap.sh` three-generation hashes.
4. **Acceptance criterion**: rewrite `experiments/json.zcr` with the new syntax, and its output on the same sample batch must be
   **byte-identical** to `experiments/json_v0.zcr` (type annotations already make the IR identical too);
   then add this program to the tests and the benchmark corpus.
5. **seed rebaselining** goes at the end of each tier, so the snapshot contains the new backend/assembler.

## 5. Expected payoff

- Usability: you can write "real programs", not just self-host.
- Correctness: widths and field offsets are the compiler's job, which cuts silent bad reads/writes (friction 2/3).
- Performance: `p[i]` → scaled-index, struct with known offsets, directly closes the gap
  mem has against `-O2`; and the JSON parser is itself a **branch/call/string-heavy**
  benchmark, filling the gap that "three microbenchmarks do not cover most scenarios".
