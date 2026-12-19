# Direction for the next Zincar language iteration

The goal is to reduce the number of decisions required to write routine code,
without turning runtime costs or safety into surprises. This is a roadmap, not
a description of current Zincar behavior. Existing programs and the frozen
source bootstrap remain supported during the additive experiments below.

| Area | Direction | First evidence before expanding scope |
| --- | --- | --- |
| Surface | A complete line can terminate a statement, `:=` introduces a local, and `=` updates an existing binding. Retain `fn` until usage comparisons justify a change. | Compile the same filter and JSONL examples both ways. Preserve existing semantics, and reject accidental same-line concatenation or undeclared assignment. |
| Values | Ordinary values are semantically independent. Fixed-size data stays inline. Dynamic storage is owned or retained; never expose a dangling view. | Length-bearing UTF-8/text and bytes first. Measure literal, unique append, retained slice, and shared modification separately. Do not freeze a reference-count or copy-on-write layout without data. |
| Mutation and resources | Use explicit short exclusive `mut` across calls, not user-supplied lifetimes. File and Directory own their handles and close deterministically; sharing is explicit, not implicit handle copying. | Positive sequential access and negative alias/escape cases. Check early errors, EOF, close exactly once, and no silent entry loss. |
| Safety and errors | Same safety rules in ordinary and optimized builds. Recoverable errors are values and propagate explicitly. Narrowing, wraparound, and truncation are different operations. | Start with tested checked integer conversions; retain current unsafe/raw APIs. Prove dynamic bounds checks and diagnostic locations before making compatibility-breaking defaults. |
| Abstractions | Infer locally; exported interfaces remain explicit. Resolve dot calls only within visible scope; do not add global overload search or implicit effects. | Type inspection and errors remain local even when implementation or unrelated imports change. Add expressive syntax only over semantics validated on real code. |
| Compiler | Keep the Zincar IR and the self-host chain. Measure fast build versus optimized build separately. Plan module interface fingerprints and dependency invalidation before persistent caches. | Cold/warm compile, private body edit, signature edit, and public generic body edit each have a separate reproducibility test. |
| Concurrency | Consider structured tasks only after value ownership and OS I/O lifetimes are stable; do not claim data-race safety early. | On cancellation wait for child cleanup. Bound resource lifetimes and make cross-task sharing explicit. |
| Tooling | One-command native tools, with an explicit low-level route. Formatter uses the approved syntax; diagnostics point to the source and explain the fix. | Run a first-time install, typed failure, and native/JIT scripts from an unrelated working directory. |

Use parameter handling, a file filter, and JSON Lines transformation as the
initial acceptance programs. Check byte-exact output and failure status first;
then compare source boilerplate, mandatory buffer sizing and unsafe blocks,
compile and first-output latency, runtime, and allocation/copy counts where
observable. A regression in one metric must not be buried by an improvement in
another. Do not infer a performance promise from a prototype or set a timing
threshold before measuring a stable workload.

## Migrate compiler source before retiring a spelling

Move live, small dependencies to named imports before removing textual
includes. Use forms understood by the last frozen source anchor, not just
by an already installed compiler. For example, a qualified quoted module
import works for shared assembler span checks without expanding them into
the caller's namespace. Keep the checks unchanged.

The frozen predecessor still requires a semicolon after a return statement,
even at the end of a line where the live compiler permits omission. Keep
those semicolons in live compiler sources until a successor anchor can
compile the migrated sources. Verify that a cold build crosses the boundary
and reaches byte-identical generations before retiring compatibility paths.
