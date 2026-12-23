# Direction for the next Zincar language iteration

The goal is to reduce the number of decisions required to write routine code,
without turning runtime costs or safety into surprises. This is a roadmap, not
a description of current Zincar behavior. Existing programs and the frozen
source bootstrap remain supported during the additive experiments below.

| Area | Direction | First evidence before expanding scope |
| --- | --- | --- |
| Surface | A complete line can terminate a statement, `let` introduces an immutable local, `var` introduces a rebindable local, and `=` updates an existing binding. Expression-level conditional values (`a if c else b`) lower to ordinary branches over typed scalar, `str`, pointer and view results. Retain `fn` until usage comparisons justify a change. | Compile the same filter and JSONL examples both ways. Preserve existing semantics, and reject accidental same-line concatenation, undeclared assignment, or retired declarations. Check conditional precedence, right-association in `else`, single condition evaluation, selected-branch-only side effects, and explicit typed branch diagnostics. |
| Values | Ordinary values are semantically independent. Fixed-size data stays inline. Dynamic storage is owned or retained; never expose a dangling view. | Length-bearing UTF-8/text and bytes first. Measure literal, unique append, retained slice, and shared modification separately. Do not freeze a reference-count or copy-on-write layout without data. |
| Mutation and resources | Use explicit short exclusive `mut` across calls, not user-supplied lifetimes. File and Directory own their handles and close deterministically; sharing is explicit, not implicit handle copying. | Positive sequential access and negative alias/escape cases. Check early errors, EOF, close exactly once, and no silent entry loss. |
| Safety and errors | Same safety rules in ordinary and optimized builds. Recoverable errors are values and propagate explicitly. Narrowing, wraparound, and truncation are different operations. | Start with tested checked integer conversions; retain current unsafe/raw APIs. Prove dynamic bounds checks and diagnostic locations before making compatibility-breaking defaults. |
| Abstractions | Infer locally; exported interfaces remain explicit. Resolve dot calls only within visible scope; do not add global overload search or implicit effects. | Type inspection and errors remain local even when implementation or unrelated imports change. Add expressive syntax only over semantics validated on real code. |
| Compiler | Keep the Zincar IR and the self-host chain. Measure fast build versus optimized build separately. Plan module interface fingerprints and dependency invalidation before persistent caches. | Cold/warm compile, private body edit, signature edit, and public generic body edit each have a separate reproducibility test. |
| Concurrency | Consider structured tasks only after value ownership and OS I/O lifetimes are stable; do not claim data-race safety early. | On cancellation wait for child cleanup. Bound resource lifetimes and make cross-task sharing explicit. |
| Tooling | One-command native tools, with an explicit low-level route. Formatter uses the approved syntax; diagnostics point to the source and explain the fix. | Run a first-time install, typed failure, and native/JIT scripts from an unrelated working directory. |
| First-contact learnability | A capable LLM with no prior Zincar examples can write routine code from the quickstart and specification with few repair iterations. Prefer conventional, uniform syntax, predictable names, checked defaults, and diagnostics that state the offending span, expected form, and concrete repair. Treat unexplained special cases as defects. | Give a fresh model only `docs/quickstart.md` and a short task (file filter, JSONL transform, or buffer helper), with no Zincar examples in the prompt. Record first-compile success, repair rounds, and diagnostics that caused avoidable confusion. |

First-contact learnability is a design goal alongside correctness, self-hosting and measured
performance. It does not excuse breaking frozen-bootstrap rules or hiding unsafe behavior. For
every new syntax form, builtin, library entry point, or diagnostic, ask whether a model or reader
who has never seen Zincar could infer the intended form from the quickstart, the specification,
and the error message alone. Prefer extending an existing pattern over adding a parallel special
case, and make a confusing error message a bug even when the rejection itself is correct.

Use parameter handling, a file filter, and JSON Lines transformation as the
initial acceptance programs. Check byte-exact output and failure status first;
then compare source boilerplate, mandatory buffer sizing and unsafe blocks,
compile and first-output latency, runtime, and allocation/copy counts where
observable. A regression in one metric must not be buried by an improvement in
another. Do not infer a performance promise from a prototype or set a timing
threshold before measuring a stable workload.

## Migrate compiler source before retiring a spelling

The guidance in this section is now implemented by the live module system:
`use std.<name>` selects a standard-library module, and `use <module>` selects
a local source that the caller lists explicitly with `--module-source PATH` or
repeated `module = PATH` entries in `zincar.pkg`. Bare `use` never searches the
filesystem. Every live `.zcr` and `.zcr.in` source uses this form, and the
launchers, manifests and test harnesses pass the matching source lists.

The legacy quoted `import` spelling has been retired from the live loader,
parser, lexer and toolchain. It now fails with a compile-time diagnostic
pointing to `use` and `include`. Frozen sources under `bootstrap/`, `seed/`,
`cc/`, `asm0/` and `seed0/` remain byte-for-byte unchanged; only older frozen
anchors still contain the quoted form, and each is compiled by its predecessor
anchor rather than by the live compiler. Keep new source on the canonical
forms.

The frozen predecessor still requires a semicolon after a return statement,
even at the end of a line where the live compiler permits omission. Keep
those semicolons in live compiler sources until a successor anchor can
compile the migrated sources. Verify that a cold build crosses the boundary
and reaches byte-identical generations before relying on newer syntax in
compiler sources.
