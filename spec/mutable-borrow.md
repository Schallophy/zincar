# Call-site mutable borrow of record values

> Status: **implemented for ordinary direct calls on named local record owners.**
> This is deliberately scoped to calls, not a general borrow checker. It adds no
> pointer type, no heap allocation, no layout change and no C ABI change.

## 1. Surface syntax

`mut` is contextual, as it already is in `mut owned_bytes` and call-site `mut owner` borrows.

```zincar
struct State { count: i64, total: i64 }

fn bump(state: mut State, delta: i64) i64 {
    state.count = state.count + 1;
    state.total = state.total + delta;
    return state.total;
}

fn main() i64 {
    var state = State { count: 0, total: 40 };
    let total = bump(mut state, 2);
    // The loan ended when bump returned; state is usable again.
    return state.total;
}
```

- A parameter type is written `name: mut RecordType`. It is accepted only on an
  ordinary safe, non-generic, non-`main` Zincar function. It is rejected on
  `unsafe fn`, generic functions, `main`, C ABI declarations and non-record types.
  This spelling is distinct from `mut name: Scalar`, which declares a mutable
  value parameter (a local integer scalar copy). Writing `mut name: Record` is
  rejected, not treated as a borrow; the diagnostic explains the distinction and
  suggests `name: mut Record` with `mut name` at the call site.
- A borrow is written explicitly at the call site as `mut owner` or `mut owner.field`. It is valid
  only as a direct argument for a parameter declared with `mut`. `let b = mut x;`,
  `return mut x;` and other expression positions are rejected at compile time.
- An ordinary identifier named `mut` keeps working when it is not followed by
  another identifier (for example `let mut = 40; return mut + 2;`).

## 2. Owner and exclusivity rules

The callee receives read/write access to a **named local record owner** in the
current function. The owner must be a `var` record binding; a `let` binding, an
ordinary by-value parameter, temporary or call result is rejected. A path such
as `mut p.right.inner` can project that owner through statically named inline
record-valued fields. Every segment must be a record field: scalar fields,
indices and dereferences cannot be borrowed. The leaf must exactly match the
parameter's nominal record type. The entire local is the empty path.

The only other accepted owner is the caller's own `mut` borrowed parameter,
and only for forwarding to another direct call expecting a parameter of the
exact same record type. Borrowed parameters cannot be projected. That nested loan pauses the parent parameter until the
helper returns; after the helper returns the parent parameter is usable again.
All other aliases are rejected (record values already copy on assignment, and a
borrowed record itself may not be copied or rebound).

Arguments are evaluated exactly once, strictly left to right:

1. Before the borrow argument position, expressions may read the future owner
   normally because the loan has not started yet.
2. At the borrow argument the specified place becomes exclusively borrowed.
3. Two loans overlap if they have the same root binding and either field path
   is a prefix of the other (including equality). Disjoint places can be
   borrowed in later arguments, including in nested calls. All other accesses
   rooted at a borrowed owner remain conservatively rejected in later
   arguments, even ordinary reads of disjoint fields.
4. The loan stays active for the whole call, including the callee body and its
   `defer` / `?` cleanup path. It ends when the call returns; the caller may then
   use the original value again.

```zincar
fn pair(a: mut State, b: mut Other) i64 { /* both owners are independent */ }

var a = State { count: 0, total: 0 };
var b = Other { a: 1, b: 2 };
pair(mut a, mut b);            // allowed: distinct owners
pair(mut p.left, mut p.right); // allowed: disjoint record fields with matching types
pair(mut a, mut a);            // rejected: overlapping / duplicate owner
update(mut a, a.total + 1);    // rejected: later argument reaches owner
sequential(mut a, 1);          // allowed: previous loan already ended
sequential(mut a, 2);
```

## 3. Callee-side rules

The callee reads and writes the record through normal field syntax. It cannot:

- copy, rebind, store or return the borrowed record as a value;
- use it as a scalar, pointer or integer, or expose it to FFI, built-ins,
  unknown functions, generics or indirect calls;
- pass it by value or to a parameter that is not `mut`;
- borrow it to a helper with a different nominal record type or through a
  non-direct call.

Field reads and writes, including nested value fields, are in place. Mutating
fields before a `defer` cleanup or a `?` early return persists. The cleanup runs
while the callee still holds the loan, result evaluation happens before cleanup,
and the caller resumes only after the whole call (including cleanup) completes.
A `?` failure returns the carrier through the existing early-return path and
runs the same LIFO cleanup; it does not release the loan early.

## 4. Lowering and ABI

A borrowed parameter still occupies one ordinary IR slot and the existing record
layout (still 1..32 bytes for ordinary by-value records). Internally that slot
contains the caller's record storage address, so field access lowers to ordinary
`load`/`store` at the existing field offsets. The caller passes the owner's
storage address plus the constant inline field offset; there is no snapshot, no full-record copy and no
hidden heap allocation. Source code cannot observe or cast that internal address.

Existing by-value record layout, parameter passing, returns, ordinary functions
and the C ABI are unchanged. C ABI continues to reject record values, including
`mut` record parameters.

## 5. Explicit limits / not implemented

- No shared/read-only borrow parameters, no lifetime syntax, no stored borrows,
  no borrow-returning functions, no borrow in locals/records/enums/globals.
- No projection through indices or pointers, no projection from a borrowed parameter,
  and no sibling reads during a loan.
- No borrow parameters on unsafe, generic, C ABI or `main`, and no indirect
  calls.
- No general borrow checker or heap/aggregate lifetime analysis.
- The ordinary by-value record limit remains 32 bytes. If a future component
  genuinely requires a larger borrowed-only record, that needs a separate
  borrow-only record proposal; this feature does not raise the by-value limit.
  The isolated JSON Writer validation fits the existing limit by splitting its
  small cursor state and independent bitmaps into separate <=32-byte records.
