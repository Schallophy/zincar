# Standard-library API audit

Baseline: main at `f9e8ead` (caller-buffered line reader). This is an
implementation backlog, not a promise of public API names. See the
[standard-library design policy](../spec/stdlib.md#api-design-convenient-defaults-explicit-control).

| Order | What to improve | What should remain available |
| --- | --- | --- |
| 1. Lines and whole-file reads | Add a growing line reader once a reusable buffer can own its allocation safely. Then reuse that ownership model for a checked whole-file read. Validate with the line filter and JSON Lines framer. | Caller-provided buffers, streaming reads, explicit size limits and distinct EOF, size and I/O errors. |
| 2. Common file and terminal I/O | Finish checked descriptor open/close; make common file and output operations compose with structured errors and cleanup. The existing slice I/O and file helpers are the starting point. | Raw descriptor and slice operations, partial counts, buffered/unbuffered choice and original I/O errors. |
| 3. JSON output | Once the safe Writer contract is settled, offer a common-case output API that does not make every caller name the output/scratch and three bitmap buffers. Use the same JSON Lines transform to compare the interfaces. | Allocation-free span parsing, explicit Writer buffers, streaming output and documented failure behavior. |
| 4. Strings and collections | Give byte inspection and search safe access to runtime strings without a forced copy; evaluate growable builders after ownership is expressible. | Explicit copies, caller-backed builders, and checked views with enforceable lifetimes. |
| 5. Paths, directories and CLI arguments | Evaluate easier path construction and directory iteration; let repeated programs drive helpers above `std.args` rather than designing a large parser up front. | Bounded path operations, streaming directory iteration without collecting entries, primitive argument access. |

For the first item, the current region APIs own no backing allocation and a
local `alloc` cannot safely escape its frame. The existing growable path list
instead relies on unsafe mapping operations and caller-managed lifetime.
Do not wrap that pattern in a copyable safe reader handle. First design
fallible reserve for an allocation-owning byte buffer, with deterministic
cleanup and an enforceable rule for views across reserve or release. A
separate scoped design is acceptable if it can enforce equivalent guarantees.
Then share the line scanner and select the capacity policy before any discard.

Do not add automatic allocation to the compiler runtime, C ABI, or explicit
arenas just to match the surface API. Existing work on typed time and checked
I/O should be reused, not duplicated.
