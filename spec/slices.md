# Array view `readonly T[]` design (tier (b) of the memory-model ADR)

> Historical design record. For current ownership, readonly/writable views, and
> migration, see [spec/v0.md §3.18](v0.md#318-array-views-t-and-readonly-t). The
> representation below is shared by both types; old mutability examples are
> not the current language contract.
>
> **Syntax update:** current views are written `T[]` (writable) and
> `readonly T[]` (read-only). The old `[]T` / `[]mut T` forms and `view_mut`
> helper were removed; arrays convert to views implicitly and ranges preserve
> the source capability.

> Status: **the v2 subset is implemented (IMPLEMENTED, 2026-12)**. It corresponds to
> section 4 (b) of [`spec/memory-model.md`](memory-model.md): a `(ptr,len)` value; the goal is to make
> the length travel with the pointer instead of relying on hand-passed conventions such as `st.n` / `wl` / `cap`.
>
> **Implemented**: `readonly T[]` for all integer widths, `bool` and `str`;
> construction accepts `alloc(N)` (only `readonly u8[]`), `[N]T` decay, string literals (only `readonly u8[]`),
> `null` (`0`), and `s[a..b]`; slices live in local variables and function parameters (including assignment and argument passing);
> reading `s[i]`, writing `s[i] = v` (a runtime check `0 <= i < len(s)`, an out-of-range access traps);
> range checks `a>=0`, `b>=a`, `b<=len(s)`; `len(s)`; `ptr(s)` (the raw exit).
>
> **v0.4 additions**: slice fields (`struct { buf: readonly u8[] }`, a 16-byte slot; supporting
> `p.f[i]` / `len` / `ptr` / `p.f[a..b]` / `p.f = s` / `p.f == 0`);
> slice returns (a hidden sret slot: the caller allocas 16 bytes and passes it as the hidden p0).
>
> **Still not implemented**: comparison between views, views of struct elements, VLA.
> The entries marked **[v1]** / **[v2]** below follow the list given here.
>
> This document answers only four questions: what problem is being solved, what a value looks like,
> whether the IR/ABI has to change, and how far the first increment goes. It does not write a
> "memory-safety vision", and it does not mix dangling/aliasing/frame escape into the slice's account.
> Constraint premise: the Python side is frozen; `compiler/` follows the syntax ladder; the IR is the waist and only allows thirteen instructions;
> the target has a single i64 value model, no generics, and dynamic Mach-O/ELF backends.

## 1. The problem: the length is a convention, not a value

Today every "array" decays into one address, and the length is stored separately:

| Location | What the length actually looks like | What goes wrong if it is left out |
|---|---|---|
| `experiments/json_safe.zcr:87-92` | `byte_at(st,i)` trusts `st.n`; `st.buf` is a `*u8` | when `st.n` and `st.buf` disagree, `st.buf[i]` still reads; the check lives only in `byte_at` |
| `experiments/json_safe.zcr:140-158` | `match_word(st,w,wl)` trusts that the caller-supplied `wl` equals the literal length | passing a wrong `wl` still compiles; `w[k]` reads outside the literal |
| `experiments/json_safe.zcr:407-422` | the capacity of `read_stdin(buf,cap)` is a parameter | `buf + total` is raw pointer arithmetic; the loop condition has to be written correctly by hand |
| `experiments/json.zcr:74-77` | `cur` only checks `pos >= st.n`, not `pos < 0` | a negative index does not trigger the check |
| `experiments/json.zcr:107-120` | the `wl` of `match_word` is separate from `w` | same as above |
| `examples/wc.zcr:54-57` | the comment admits it itself: "without this check it reads past the allocation by n" | a silent out-of-range read |
| `rt/zcr.zcr` | `zcr_strlen` ends by finding the 0; a string has no length | scanning a non-string just keeps reading |

`[N]T` only closed one notch in 2026-12: the index of a static length N gets a trap inserted by the frontend
(`gen_bounds_check` at `compiler/codegen.zcr:1183`, the regression is in `tests/front.sh [3b2]`).
But `*T` and "the length lives in a variable next to it" are still not checked at all. The conclusion matches section 6 of the ADR:
**what is missing is not the checking code, it is that the length is not bound to the pointer as one value.**

A slice buys exactly three things:

1. One value carrying both address and length: `let s: readonly u8[] = buf[0..n];`;
2. `s[i]` / `s[i] = v` automatically check `0 <= i < len(s)`, without the caller having to pass an `n` again;
3. `len(s)` is an attribute of the type, not a second convention; the parallel variables `st.n`, `wl`, `cap`
   disappear from the parameter lists and the structs.

What it does not buy: dangling, aliasing, frame escape, uninitialized reads, thread safety. Those are still handled separately in section 5 of the ADR.

## 2. Representation options

### (i) Two values, two temporaries/registers, no aggregate type

A value is just the two i64 of `(ptr, len)`; the frontend knows they belong together, the IR does not.

- **Pros**: zero change at the IR waist -- the thirteen instructions and the three kinds of `Val`
  (`tN` / `pN` / immediate) all stay; zero change in the backend; the existing argument passing and stack arguments (from the 7th on) are reused as-is;
  no allocation, no new `alloca`; `sys_read(fd, ptr, n)` already has the same shape.
- **Cons**: every bit of "value" bookkeeping in the frontend doubles: the variable table, the actual arguments,
  the return values, the assignments, the comparisons, the member accesses. The IR text does not show
  "this is a slice", only a pair of adjacent temporaries, which costs one layer of naming when debugging. `Ret` has only one value, so a slice return needs another mechanism (see §3).

### (ii) The fat pointer struct `{ptr,len}`

The language level writes the slice as `struct Slice { ptr: *T, len: i64 }`.

- **Current obstacle**: the struct of `spec/v0.md §3.16` can only be used through `*Struct`;
  the fields are limited to base types and pointers; there are no by-value structs, no struct fields, and no struct
  assignment. The `field_width` at `compiler/codegen.zcr:207` explicitly rejects by-value nesting and arrays.
  So `Slice` would either always live on the heap/stack and be pointed at by a `*Slice` (one more level of indirection, and it introduces
  a lifetime), or "by-value struct" would have to be added first -- that is a bigger tier than slices, and it moves
  the ABI, the assignment semantics and the comparison semantics.
- **What it could reuse is only the layout**: two 8-byte slots, 8-aligned. That is exactly the shape used internally by
  the recommended approach, but it is **not exposed as a language type**.

### (iii) `[N]T` with a runtime N (dynamic array)

- Today's `[N]T` is a compile-time type: N is encoded in the type code (`compiler/parser.zcr:378`:
  `bit8=array marker, bit9+=length`), it allocates no memory, and N takes part in the static bounds check.
  Turning N into a runtime value makes the same syntax mean both a "compile-time block" and a "runtime view".
- **Cost**: the type code can no longer determine the length on its own; every `[N]T` value becomes a pair; all
  the call sites of `tc_arr_len` / `tc_is_arr` have to distinguish static from dynamic; the user cannot tell where `N` comes
  from. A dynamic array usually also implies a capacity, growth and mutability, while here only a "view" is needed.
- Conclusion: do not convert `[N]T`. Add `readonly T[]` for the view, and keep `[N]T` as the compile-time block.

### (iv) The bounded pointer `*T`, with the length attached to the type

- If the length is in the type and is a constant, it is `[N]T`, nothing new; if it is a runtime value, the type cannot hold it and
  the value still has to carry a pair -- back to (i).
- If every `*T` carried a length, the compiler's own raw pointers would be gone: the `halloc` in `compiler/ir.zcr`
  and the operand tables of `compiler/backend.zcr` both rely on integer offsets and pointer conversions.
  Keeping a set of `raw *T` and layering a bounded `*T` on top means a second pointer language, with syntax and diagnostics
  that diverge.

### Recommendation: the layout of (ii) for the value, the paired temporaries of (i) for the lowering

Add the type `readonly T[]`, which semantically is one value:

```
readonly T[]  =  (ptr: *T, len: i64)
```

But the IR has **no** `readonly T[]` type and no new value shape. The frontend lowers a slice expression into
two ordinary i64 temporaries; at a function boundary it is two ordinary parameters. The language level does not expose
`struct Slice`, so there is no by-value struct, no extra allocation and no lifetime.
This keeps the IR waist intact, reuses the endpoint layout, and writes "the length is bound to the pointer" into the type.

The reasons, ordered by the repository constraints:

1. **Self-hosting**: `compiler/` is raw code as a whole and cannot be made checked first; a slice must be an addition,
    it cannot require the compiler itself to use it first. Paired temporaries impose zero requirements on `compiler/`.
2. **No generics**: the element type of `readonly T[]` is a concrete type and needs no monomorphization; the stride
    is the scalar width defined in §3.15.
3. **The single i64 value model**: a pair of i64 is the most natural extension and introduces no new value category.
4. **The dynamic Mach-O/ELF backend**: it only emits `load/store/add/cmp/br/syscall` and does not touch
   the file format, the syscall numbers or the stack alignment.

## 3. IR / ABI impact

### 3.1 The waist: no new value shape, no new instructions

IR's `Val` has only `tN` / `pN` / immediate, each an i64 (`ir/model.py:28-60`).
A slice is **two** `Val`, not merged into one. The lowering of `s[i]` lands entirely on the existing instructions:

```
; premise: s has already been expanded into tptr / tlen, i has already been evaluated into ti
tbad  = ti < 0
br tbad, Ltrap, L1
L1:
tbig  = ti >= tlen
br tbig, Ltrap, L2
L2:
toff  = ti * W            ; W is 1, 2, 4 or 8
taddr = tptr + toff
tval  = load[taddr + 0]   ; a write is store[taddr + 0] = v
jmp Ldone
Ltrap:
; syscall write(2, "<file>:<line>: index out of bounds\n", ...)
; syscall exit(1)
Ldone:
```

This is exactly what `gen_bounds_check` (`compiler/codegen.zcr:1183`) already does today for `[N]T`:
just replace the constant N with the runtime `tlen`. The check of `[N]T` has already shown that this lowering holds on the existing
IR; the slice only makes the length come from the value instead of the type code.

**No changes needed** to: `ir/model.py`, `ir/printer.py`, `ir/interp.py`,
`compiler/ir.zcr`, `compiler/backend.zcr`, `compiler/backend_arm64.zcr`, `compiler/as.zcr`.
The IR interpreter therefore remains an independent referee for slice behavior: the same IR must give the same result in the interpreter and in machine code.

### 3.2 Parameters, return, fields, assignment, comparison

| Position | How a slice passes | Cost / constraint |
|---|---|---|
| **Function parameters** | `fn f(s: readonly T[])` expands into two IR parameters `p(2k)`, `p(2k+1)`; the call site pushes the ptr/len of the argument expression into the parameter table in order | IR is still a contiguous `p0..pN-1` (`ir/README.md` §4); the backend `Call` already supports any argument count and stack arguments from the 7th on (`compiler/backend.zcr:556`), so no new ABI is needed. A slice parameter takes two register slots: on x86-64 three slice parameters use up all 6 integer argument registers, arm64 has 8 |
| **Function return** (implemented) | A hidden return slot: the caller `alloca 16`s it and passes the address as the extra first argument p0; the callee `store[p0+0]=ptr; store[p0+8]=len; ret 0`s; the caller then `load`s both. `return s` / `s[a..b]` / `f()` / `0` / `return;` (null) are all supported | `Ret` has only one value, and this is the only way that adds no IR instruction. Signature offset: the declared parameters of a slice-returning function start at p1. The call result can be bound, passed, used with `len`/`ptr`, indexed or ranged. |
| **struct field** (implemented) | `buf: readonly u8[]` is two 8-byte slots: `ptr @ off`, `len @ off+8`; the struct size is rounded up to 8 | `field_width` returns 16; `p.f` reads two `load`s and `p.f = s` writes two `store`s. **A field access still has to load ptr and len every time**, so the hot path is no faster than today's `st.buf/st.n`; what is saved is "forgetting to pass n", not the two loads. |
| **Assignment / `let`** | `s = t` is two `Copy`s; `let s: readonly T[] = ...` occupies two variable slots | The variable record is 48 bytes now (`compiler/limits.zcr:65`) and needs a second slot (64 is recommended). The meaning of `VARS_MAX` is unchanged. |
| **Comparison** | Only `s == 0` / `s != 0` are defined to mean null (checking `ptr == 0`); an empty slice uses `len(s) == 0` | No `==` between slices: that would compare either the address (identity) or the contents, and neither is the semantics wanted here. Not defining it produces no ambiguity. |
| **Condition** | `if (s)` is a semantic error; you must write `if (s != 0)` or `if (len(s) > 0)` | The condition is still an i64; a slice is not silently treated as a boolean. |
| **Length / address** | `len(s)` returns the length temporary; `ptr(s)` returns the base address (`*T`) | Both are **inlined in the frontend** and emit no IR instruction. `ptr(s)` is the raw boundary: adding after it puts you back in unsafe. |

### 3.3 The compiler's own raw code does not move

`compiler/` and `rt/` keep using `alloc`, `halloc`, `get64`/`put64`, integer-to-pointer
conversion and arena bump. A slice is a new type for user code and does not require the compiler to migrate first; the ADR's
division into "safe user code, explicit raw boundaries" is unchanged. A `readonly T[]` appearing in `compiler/` can only
happen in some future generation of a **deliberate** rewrite, not in the premises of this round.

## 4. Spec increment (the next edition of `spec/v0.md`)

> What is written here is the target syntax and semantics. The implementation order is in §6; entries marked **[v1]**
> are what the first increment must have, and entries marked **[v2]** can come later.

### 4.1 Type

```
type := "*"* TYPE_NAME
      | "[" INT "]" TYPE_NAME     // [N]T: compile-time length
      | "[]" TYPE_NAME            // [v1] readonly T[]: slice, runtime length
```

- The element type of `readonly T[]` can be any scalar in §3.15. A `str` element is an 8-byte address.
  Struct elements are still rejected. Copying a pair preserves the element type, including
  for ranges, field accesses and call results. Equal-size types are not interchangeable:
  a view cannot implicitly turn integers into strings or bytes into booleans. Deliberate
  same-width reinterpretation requires an unsafe context. Different strides are always rejected.
- `readonly T[]` is not an alias of `*T`: `*T` is still a raw pointer without a length, and `[N]T` is still a compile-time block.
- Type inference: `buf[0..n]`, `st.buf` (a `readonly T[]` field) and a `readonly T[]` parameter of `f` infer `readonly T[]`;
  `alloc(N)` is still **not inferred** and must be annotated (the existing rule of `§3.17`).

### 4.2 Construction

| Syntax | Result | Notes |
|---|---|---|
| `let s: readonly u8[] = alloc(N);` | `(addr, N)` | **[v1]** `alloc` allocates by bytes, so only `readonly u8[]` is allowed; `readonly i64[]` has to be written as a `[N]i64` view first. The old syntax `let p: *u8 = alloc(N)` is unchanged and still raw |
| `let s: readonly T[] = a;` (`a: [N]T`) | `(a, N)` | **[v1]** the array decays into a slice, with the length taken as N |
| `let s: readonly u8[] = "abc";` | `(addr, 3)` | **[v1]** the length is the byte count of the literal, excluding the trailing 0 |
| `s[a..b]` | `(s.ptr + a*W, b-a)` | **[v1]** see §4.3 |
| `f(s)` (`f`'s parameter is `readonly T[]`) | copies both slots | **[v1]** the argument must be an expression of slice type (a variable/field/slice expression); `f(alloc(N))` has to bind first |
| `p.f = s` | writes both slots | **[v2]** slice field |
| `return s` | hidden return slot | **[v2]** |

No implicit conversion from `*T` to `readonly T[]`: that would turn "where does the length come from" back into a guess. To build a slice
from a raw pointer you can only go through the explicit unsafe conversion (see §4.5).

### 4.3 Indexing and slices

- `s[i]` reads and `s[i] = v` writes; `s` must be a `readonly T[]`. Address = `s.ptr + i * W`.
- Check: `i < 0 || i >= len(s)` → write
  `<file>:<line>: index out of bounds\n` to stderr and `exit(1)`. It uses the same message and the same
  exit code as `[N]T`, without adding a diagnostic category.
- The slice `s[a..b]`:
  - It first checks `a >= 0`, `b >= a`, `b <= len(s)`; on failure it writes
    `<file>:<line>: slice out of range\n` and `exit(1)`.
  - The result is `(s.ptr + a*W, b - a)`, which is a **view** and does not copy the underlying bytes.
  - `a` and `b` are each evaluated once, strictly from left to right (`§3.5`).
  - `s[0..0]` is legal and gives a slice with `len == 0`; `s[0..len(s)]` is the whole thing.
- `len(s)` returns an `i64`; it also returns the constant N for `[N]T` (unified along the way in `[v1]`).
- `len` / `ptr` join the closed set of builtin names in `§3.11` (user functions cannot redefine them), but they
  **do not map to an IR instruction**: the frontend directly returns the second/first slot of the slice. The type of `ptr(s)` is
  `*T`, a new raw exit (see §4.5).
- The base of an index/slice expression is evaluated only once, and the check and the address computation share the same temporary
  (the same requirement as the `once.zcr` case of `[N]T`).

### 4.4 null and empty

- **Null slice**: `ptr == 0 && len == 0`. `ptr == 0 && len != 0` is not allowed in construction.
- `s == 0` / `s != 0` test for null (looking only at `ptr`); writing the symmetric `0 == s` / `0 != s`
  means the same (comparison is symmetric). No other slice comparison is done.
- **There is no `null` literal in the language**: construction writes `0` and the empty test writes `s == 0` or
  `len(s) == 0`. This avoids the ambiguity of the "same value model" such as `null == false`.
- **Empty slice**: `len == 0` and `ptr` may be non-zero (for example `s[0..0]`).
  The empty slice is legal to form and to pass around.
- `s[i]` on a null/empty slice always traps (`len == 0`); `s[0..0]` on null gives an empty slice that is still null, which is legal.
- No "automatic null-dereference check": a slice itself is not a pointer dereference; `s.ptr[i]` is still
  a raw `*T`, unchecked.

### 4.5 Still explicitly unsafe

A slice only guarantees "the length travels with the value + index/slice checks". The following remain raw boundaries and do not go into the slice's account:

- The frame lifetime and escape of `alloc`: a slice does not prevent returning a slice of the current frame;
- Building a pointer from an integer/raw pointer, `*T` arithmetic, `get8/put8/get64/put64`;
- Doing pointer arithmetic after `ptr(s)`, or passing `ptr(s)` as the address argument of `sys_*`;
- Aliasing, mutability, uninitialized reads, data races;
- `rt/` and `compiler/` themselves.

`ptr(s)` together with `get8`/`put8` forms a "grep-able raw line": if they appear in safe code,
a reviewer knows at this point that the boundary of the slice has been crossed.

### 4.6 Example

```c
const N = 8;

// The parameter is a single slice; the length is no longer passed separately by the caller.
fn sum(s: readonly i64[]) i64 {
    var i = 0;
    var r = 0;
    while (i < len(s)) {
        r = r + s[i];
        i = i + 1;
    }
    return r;
}

fn main() i64 {
    let a: [8]i64 = alloc(N * 8);    // the old syntax is unchanged: a static block (alloc allocates by bytes)
    a[0] = 1; a[1] = 2; a[2] = 3; a[3] = 4;
    a[4] = 5; a[5] = 6; a[6] = 7; a[7] = 8;

    let s: readonly i64[] = a;                // (a, 8)
    let t: readonly i64[] = s[2..5];          // it checks 2<=5<=8, with length 3
    return sum(t);                   // 3+4+5 = 12
}
```

In IR, `sum` is `fn sum(p0, p1)`: `p0` is the data address and `p1` the length; the construction of `t`
is `ptr = p0 + 2*8` and `len = 3` plus the three check branches. There is no fourteenth instruction.

## 5. Migration path

The three types coexist, each covering a section without replacing the others:

| Type | Length | Check | Typical use |
|---|---|---|---|
| `*T` | none | none (unsafe) | `compiler/`, `rt/`, arena, the old syntax of `alloc` |
| `[N]T` | compile-time constant | a trap inserted by the frontend | fixed-size blocks, node arrays, stack buffers |
| `readonly T[]` | runtime value | a trap inserted by the frontend | input views, `buf[0..n]`, passing buffers across functions |

**No semantic migration from `[N]T` or `*T`**: `[N]T` is still "an address of N Ts, with no allocation";
`*T` is still explicitly unchecked. A slice is an addition, not a replacement. So the `seed/` snapshots and the old `zincar1`
can still compile the old sources.

The order (consistent with `spec/json-language-features.md` §4 and `seed/README.md`):

1. Implement `readonly T[]`, slices and
   `len`/`ptr` with the **old syntax** in `compiler/parser.zcr` / `compiler/codegen.zcr`; `compiler/` itself does not write `readonly T[]`;
2. `PY=python3.12 ./tools/bootstrap.py` for the three-generation hash; `seed1` compiles only `seed/`,
   and `seed/` has no slices, so the first step is unaffected;
3. Add tests and goldens: the new test files may write slices; not a single byte of the existing goldens changes;
4. Rewrite `experiments/json_safe.zcr` with the new syntax (the goal: `st.n`, `wl` and `cap` disappear from
   the parameter list and the struct; the `w[k]` of `byte_at`/`match_word` becomes `s[i]`), with
   byte-identical output to `json.zcr`;
5. Re-baseline the stable `compiler/*.zcr` into `seed/` (once at the end of each tier, see `json-language-features.md`).

The key to **avoiding a second language** is: no change to the semantics of `*T`/`[N]T`, no new backend, no new
IR instruction -- `readonly T[]` is just one type in the same grammar. The Python side does not follow, and does not
need to: it compiles only `seed/`.

## 6. Cost, risk, first increment

### 6.1 Workload

| Part | Estimate | Notes |
|---|---|---|
| parser/lexer | 60–100 lines | the `readonly T[]` branch; `..` needs the two `.` merged into one token (`compiler/lex.zcr:242` currently treats `.` as a single character), or recognize adjacent `DOT DOT` in the parser |
| type encoding and inference | 30–50 lines | add a tier to `tc_is_slice` / `tc_elem_type`; `expr_type` recognizes slice expressions, the `st.f` field and `len`/`ptr` |
| codegen variables/bindings/assignment | 100–150 lines | add a second slot to the variable record (`VARS_BYTES 48→64`); `declare` / `gen_binding` / `gen_assign` write twice |
| codegen parameters/calls | 60–100 lines | `sig_add` records the slot count; `gen_args` expands slice arguments; `gen_fn` declares parameters with two slots. `compiler/backend.zcr` is not changed |
| codegen indexing/slices | 80–120 lines | reuse `gen_bounds_check` (swap N for the len temporary); add the slice range check |
| `len` / `ptr` | 30 lines | inlined in the frontend, no IR |
| tests + goldens | 150–250 lines | see §6.3; no change to the existing goldens |
| **v1 total** | **about 500–700 lines, 3–5 days** | excluding the json rewrite and the seed re-baseline |
| v2: fields/returns | +300–500 lines | the 16-byte field layout; the hidden sret changes the signature and the call site |
| full wrap-up | 1.5–2 weeks | the json rewrite + the seed re-baseline + documentation |

### 6.2 The real blockers (not "hard", but "it cannot be built without them")

1. **The single-value assumption of codegen**: `gen_expr` returns one `V(tag,num)` everywhere, the variable record
   has one slot, `declare` one slot, and `gen_args` one value per argument. A slice needs "a pair of values" through
   these points. The minimal approach is to add a pair table to the value record area (`VT=2` as the index),
   or in v1 only allow a few fixed forms (variable/field/slice expression); without this step, every function
   afterwards silently assumes "a slice is one temporary".
2. **`Ret` has only one value**: a slice return must go through the hidden sret (or be forbidden until v2).
   This necessarily changes `sig_add` / `gen_call` / `gen_fn`, and is not something "adding one instruction along the way" can solve.
3. **`alloc` is still a literal**: a slice does not solve VLA. The runtime length comes from a slice/string/
   `[N]T`, not from the dynamic n of `alloc(n)`; the third item of section 6 of the ADR is still open.
4. **Frame escape is not done**: returning a slice of the current frame is still legal; a slice only turns "out of range" into a defined failure,
   it does not solve dangling.
5. **Element width (resolved)**: `readonly i16[]`, `readonly u16[]`, `readonly i32[]` and `readonly u32[]` now reuse the same width-aware loads and stores as globals.
6. **`ptr(s)` is a new raw exit**: without it, `sys_read`/`sys_write` cannot get
   the address; with it, it must be written into the unsafe list, otherwise the "safe zone" leaks another piece.

### 6.3 The recommended first implementable increment (v1)

**Scope**: `readonly T[]` appears only in local variables, function parameters, assignments and `[i]` / `[a..b]`;
construction allows only `alloc(N)` (only `readonly u8[]`), `[N]T` decay and string literals; `len`/`ptr`
are inlined; **no** slice fields, slice returns, slice comparison or struct slice elements. That way:

- Not a single line of IR/interpreter/backend changes;
- The `buf` of `json_safe` can still be a `readonly u8[]` local (or `st.buf` stays a `*u8` +
  `st.n`, until the v2 fields);
- The most common path, "`buf[0..n]` + passing the slice to a function", no longer passes the length by hand.

**Acceptance tests** (suggested as a new section of `tests/front.sh`, leaving the old goldens alone):

1. **IR shape**: `fn f(s: readonly i64[]) i64 { return s[0]; }` compiles to `fn f(p0, p1)`,
   with two comparisons + two `br`s + the `syscall exit` of the failure block in the IR, and no new instruction;
   the `p[0]` of a `*T` still produces no trap message (guarding that `*T` is unchecked).
2. **Correct at runtime**: `let a: [8]i64 = alloc(64); let s: readonly i64[] = a; let t = s[2..5];
   sum(t)` returns 12; the `len` of `s[0..0]` is 0; `a[0]` is evaluated only once in the same expression
   (following the shape of `once.zcr`).
3. **trap**: `s[len(s)]` → exit 1 + `<file>:<line>: index out of bounds`;
   `s[3..2]` / `s[0..len(s)+1]` → exit 1 + `<file>:<line>: slice out of range`; a negative index behaves the same.
4. **null/empty**: `var n: readonly u8[] = 0; if (n == 0) ...` is legal; `len(n) == 0`;
   `n[0]` traps; `n[0..0]` is still null and does not trap.
5. **Regression**: `PY=python3.12 ./tools/bootstrap.py` gives the same three-generation hash;
   `tests/front.sh` and `tests/semantics.sh` pass; `experiments/json_safe.zcr`
   still compiles without being rewritten (the old type path is unaffected).
6. **Prototype differential comparison**: the four outputs of `experiments/slices_proto/run.zcr` are identical; the accessor
   instruction count does not exceed today's `at_ctx` (see the appendix).

### 6.4 Conclusion

- The representation is **(i) paired temporaries**, the semantic layout is **the `{ptr,len}` of (ii)**; the IR is untouched.
- The first increment only does "parameters/locals + construction + indexing/slices + `len`/`ptr`",
  about 500–700 lines, with zero changes to the IR/backend.
- The real gain is **not being able to forget the length**, not speed: a struct field still has to load two slots every time,
  the same price as today's `st.buf/st.n`; paired parameters in registers save two loads compared to a struct
  (the prototype measured `at_pair` 39 instructions vs `at_ctx` 44 vs `at_static` 37).
- Not done, or not done yet: slice returns, slice fields, comparison between slices, VLA, frame escape, GC/RC.

### 6.5 v1a implementation record (2026-12)

- Frontend: `compiler/parser.zcr` accepts `readonly u8[]` and rejects other element types and slice returns on the spot;
  `compiler/codegen.zcr` lowers a slice into a pair of ordinary i64 (ptr/len), the variable record grows 48→64 bytes,
  and the signature record 32→40 bytes (the declared parameter count and the IR slot count are kept apart); `compiler/limits.zcr` follows
  with `VARS_BYTES` / `FNS_BYTES`. `seed/` has been re-baselined against the new source.
- IR, interpreter, both backends and the assembler have **zero changes**; the default IR/assembly of a non-slice program is byte-identical.
- The index check has the same shape as for `[N]u8` (`i < 0 || i >= len`), with the message
  `<file>:<line>: index out of bounds` and exit code 1.
- Known limitations:
  - The base of an index/`len` must be a variable or a parameter; a slice in `p.f` or returned by a call is rejected
    (diagnostic: slice indexing only supports variables/parameters).
  - Every slice parameter occupies **two ABI slots** (ptr, len); from the 7th slot on, stack arguments work as usual.
  - The N of `alloc(N)` still has to be a literal or a constant; slices do not solve VLA.
- Regression: `tests/front.sh [3b3]` covers construction, out-of-range, negative index, strings, `[N]u8` decay,
  argument passing, assignment and null; the arm64 / x86-64 three-generation hashes are recorded again after this rebaseline
  (see `README.md` and `MAC.md`).

---

## Appendix: the `experiments/slices_proto/` prototype (not a slice implementation)

`pair_cost.zcr` puts four ways of fetching a value into one program using today's language:

| accessor | Shape | `.cas` instruction lines |
|---|---|---|
| `at_ctx(c,i)` | the `buf` + `n` of a `*Ctx` (today's `st.buf/st.n`) | 44 |
| `at_pair(buf,n,i)` | paired parameters, a hand-written `if (i<0 \|\| i>=n)` | 39 |
| `at_checked(buf,n,i)` | paired parameters, two hand-written sequential `if`s (the shape of `gen_bounds_check`) | 37 |
| `at_static(b,i)` | `[64]u8`, checked automatically by the frontend | 37 |

The run result is `ctx=40320000 pair=40320000 static=40320000 checked=40320000`,
all four are identical and it exits 0. To reproduce:

```sh
PY=python3.12 ./tools/bootstrap.py
bin/zincar run experiments/slices_proto/run.zcr --raw
```

How to read it (do not over-interpret):

- The 37 instructions of `at_static` are the **target shape** of the automatic slice check: two comparisons + two branches +
  the failure block, without the short-circuit label of `||` and the 0/1 normalization. The slice lowering should use
  `gen_bounds_check` directly; do not write `||` first and let the frontend add a normalization afterwards.
- The 39 instructions of `at_pair` show that a hand-written `||` costs one extra label; those 2 instructions are not the cost of the slice itself,
  they are the cost of boolean expressions today.
- The 44 instructions of `at_ctx` show that when the length and the pointer are kept apart, every access first has to load two
  fields from the struct. A slice living in a struct field **costs the same** -- the gain is "it cannot be forgotten or
  passed wrong", not two loads fewer.
- All three loop 20000×64 times inside the same function; the instruction count comes from the `.cas`, not from wall
  time, to avoid the noise of "the machine is a bit faster today".
