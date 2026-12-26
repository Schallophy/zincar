# Result discard migration preflight

Checked at baseline `d0eb802`. Safe mode accepts a bare call returning
`std.result.Result<i64,i64>`, including when its result is `Err`. This is not
error propagation. An incomplete match is already rejected; an exhaustive
match with visibly empty arms is the explicit no-op available today:

```zincar
match (action()) {
    case Ok(_) {}
    case Err(_) {}
}
```

Do not advertise `let _ = action()` as a discard operator: outside match
patterns, `_` is currently a binding, and a second such declaration in the
same scope is rejected as a duplicate. The existing owner-backed
`Result<Text,E>` restriction rejects both bare statements and that binding.
Do not weaken this restriction in a scalar-result improvement.

## First-party compatibility sample

The baseline survey grep for the former `std:result` and relative result imports
found ten direct users: two examples, seven fixtures, and one experiment
(now migrated to `use std.result` or `use result`). Review of direct calls in that sample found propagation
with `?`, return forwarding, and exhaustive matches, not a bare discarded
standard Result. This is not a whole-program result-flow analysis: indirect
imports, nested generics and external projects need separate review. Bare
scalar-returning calls and user enums with Result-like names or tags should
not be interpreted as the standard Result.

## Reproduce

The historical standalone preflight harness has been retired. The current explicit
discard regression lives in `tests/acceptance.zcr`: it builds
`tests/fixtures/result-discard-explicit.zcr` in unoptimized and optimized
checked modes and rejects both owning `Result<Text,E>` discard and discard of
a non-Result value. Run it with:

```sh
./bin/zincar test acceptance
```

A future opt-in diagnostic can extend those native negative cases if a
narrower migration policy is introduced; keep the compatibility boundary and
owned-value restrictions pinned.

Next: agree on readable explicit discard syntax with real repeated-discard
semantics, then prototype a default-off diagnostic at the typed expression
statement boundary for authenticated non-owning standard Result only. Never
infer the type from its spelling or the presence of `Ok`/`Err` tags. Do not
turn this into unused-binding analysis or flip the default before measuring
compatibility on real programs.
