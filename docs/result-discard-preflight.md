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

The baseline survey grep for legacy `std:result` and relative result imports
found ten direct importers: two examples, seven fixtures, and one experiment
(now migrated to `use std.result` or `use result`). Review of direct calls in that sample found propagation
with `?`, return forwarding, and exhaustive matches, not a bare discarded
standard Result. This is not a whole-program result-flow analysis: indirect
imports, nested generics and external projects need separate review. Bare
scalar-returning calls and user enums with Result-like names or tags should
not be interpreted as the standard Result.

## Reproduce

From a source-built checkout, pass the checkout's compiler path (adjust the
name for the installation/host):

```sh
python3 -I -B tests/result_discard_preflight.py --compiler .build/zincar1
```

The probe executes the exhaustive no-op on native and IR, with and without
optimization, checking that both `Ok` and `Err` calls run exactly once. It
also checks current acceptance, type-identity controls, exhaustiveness and
the owned Text boundary. A future opt-in diagnostic can run the corresponding
compiler binary with that policy enabled (pass its flag via
`--compiler-flag=FLAG` if needed) and select
`--expect-implicit=rejected --discard-diagnostic 'expected fragment'` to
check the narrow policy without weakening compatibility controls.

Next: agree on readable explicit discard syntax with real repeated-discard
semantics, then prototype a default-off diagnostic at the typed expression
statement boundary for authenticated non-owning standard Result only. Never
infer the type from its spelling or the presence of `Ok`/`Err` tags. Do not
turn this into unused-binding analysis or flip the default before measuring
compatibility on real programs.
