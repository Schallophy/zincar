# Experimental design: exclusive calls on disjoint record fields

Status: implemented. The normative contract is in [mutable-borrow.md](../../spec/mutable-borrow.md).

```zincar
struct Counter { value: i64 }
struct Pair { left: Counter, right: Counter }

fn update(a: mut Counter, b: mut Counter) i64 {
    a.value = a.value + 1
    b.value = b.value + 2
    return a.value + b.value
}

fn main() i64 {
    var pair = Pair { left: Counter { value: 19 }, right: Counter { value: 20 } }
    return update(mut pair.left, mut pair.right)
}
```

## Proposed first contract

- A new argument is `mut local.field[.field…]`, where `local` is a named
  writable local **value record** and every path segment selects a
  statically resolved inline **record-valued** field. Match the leaf's
  exact nominal type against the callee's existing `mut Record`
  parameter. A projected argument does not introduce a new parameter
  type or escape rule.
- A place consists of the declaration binding (not its spelling) and
  the ordered list of resolved field declarations. The whole local is
  the empty path. Two places overlap if their root bindings are equal
  and either path is a prefix of the other. This includes equality.
  Distinct roots and sibling branches of the same root are disjoint.
  Value records have no overlapping fields, and eligible paths do not
  dereference anything. Do not use runtime address comparisons.
- Evaluate arguments once, left to right. Each loan starts as its
  argument is evaluated. A later `mut` argument may borrow a disjoint
  place, including a disjoint projection in a nested ordinary call.
  Retain the current conservative restriction on **other** later
  accesses rooted at a borrowed local, even if they name another field.
  This phase does not synthesize snapshots or split ordinary reads
  and writes. Earlier reads are unchanged.
- The callee uses the existing borrowed-record rules. The loan stays
  active through normal and early return, including `defer` cleanup.
  A callee can forward its borrowed parameter as a **whole**, exactly
  as today. It cannot create a projected loan rooted at a borrowed
  parameter in this phase. No borrowing from readonly bindings,
  by-value parameters, temporaries, arrays, dereferences or scalar
  fields. No stored/returned loans, pointer access, FFI, generic
  functions or indirect calls. The existing whole-owner behavior
  remains available.
- Keep the internal slot and value layout. Use the root storage
  address plus the existing checked-in-layout constant field offset;
  don't copy the subrecord or allocate separate storage. The existing
  record size limit and the external ABI are not changed.

Consequently, `op(mut p.left, mut p.right)` and
`op(mut p.left, mut p.right.inner)` can succeed when types match.
`op(mut p.left, mut p.left)`, `op(mut p, mut p.left)` and their
reverse order fail. `op(mut p.left, p.right.value)` remains
conservatively rejected for now. `op(p.left.value, mut p.left)` is
permitted when the first expression does not itself leave a loan
active. `transform(mut p, p)` remains rejected; Nova's proposed
snapshot semantics need separate value-semantics work.

## Run

From the checkout with a compiler built from that checkout:

```sh
python3 -I -B experiments/record-field-borrow/check.py --compiler .build/zincar1
```

Pass the actual executable path, e.g. `.build/zincar1.aarch64` on Apple
Silicon or the installed `zincar1.exe` on Windows. Target mode runs the
new cases in checked IR, with and without optimization; baseline mode is
for reproducing the original rejection with an older compiler.
