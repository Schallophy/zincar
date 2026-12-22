# How Zincar became self-hosting

This is a historical record, not an install guide, language specification
or statement of current capacity. See the [quick start](quickstart.md)
to use Zincar now and the [bootstrap specification](../spec/bootstrap.md)
for the current source-to-tool contract.

## From the demonstration to a compiler

1. A 164-byte hand-written ELF in [`seed0/`](../seed0/) printed a greeting
   with two syscalls. The early Python assembler, [`asm0/`](../asm0/),
   produced the same bytes from assembly. This executable demonstration
   is distinct from the frozen compiler seed.
2. Python supplied working IR tools, lexer, parser, lowering and backend
   before the toolchain could build itself. Zincar implementations then
   replaced those stages one at a time, with byte comparisons,
   deterministic differential inputs and native execution.
3. Self-hosting meant a compiler could build the next compiler; a stronger
   checkpoint required successive generations to agree byte for byte.
   The assembler was rebuilt first when the growing compiler no longer
   fit the old assembler's smaller symbol table.
4. The Python implementation was frozen against [`seed/`](../seed/).
   The legacy installer reaches the live [`compiler/`](../compiler/) through successive
   immutable source anchors. The old Python implementation is a bootstrap
   dependency, **not** a second compiler that tracks current features.
5. The native source bootstrap later replaced the historical ladder for cold
   verification. A per-host auditable hex0 decodes one restricted seed,
   the shared scalar compiler builds the live production tools, and the
   production compiler recompiles the unchanged sources to verified fixed
   points. Linux x86-64, both Mac architectures and Windows x64 have
   independent native replays. The legacy installation path remains during
   migration; see the [native source contract](../spec/bootstrap.md).

The historical development-stage table, timings, capacity measurements, and exact
case examples are preserved in the
[previous README at ba0cd80](https://github.com/Schallophy/zincar/blob/ba0cd80b9800cfe1bcd71e62e0cdf0e2ecc23a2c/README.md).
Its early commands and numbers describe the versions being recorded.

## Why agreement alone was not enough

| Historical finding | Lasting test or design lesson |
| --- | --- |
| A scalar `let` and the variable it was copied from shared one slot in both implementations. | Compare against independent expected semantics, not only a second compiler given the same wrong IR. |
| Decimal output of the minimum signed integer emitted only the minus sign in both native and interpreted execution. | Use hand-checked numeric edge cases in addition to differential testing. |
| The early assembler treated a semicolon inside a quoted data string as a comment; a parser error string exposed the missing byte. | Test data and escaping at the stage consuming them, then run the generated program. |
| Diagnostic lengths and the ordering of overlapping string failures differed between implementations. | Fixed-seed random inputs and exact stderr made apparently similar failures distinguishable. |
| After including runtime text, diagnostics pointed at expanded offsets rather than the physical source line. | Record original files and lines during expansion, including errors in included files. Separately test path identity and include cycles. |
| A single read could leave input behind; interpreter exit was printed as an extra stdout line. | Exercise short reads and end-of-input boundaries; assert stdout, stderr and exit status separately. |
| Both compilers rejected a case, but minor diagnostic differences and mismatched capacity limits slipped through substring tests. | Use exact diagnostics and boundary pairs where the contract demands them. |

Those lessons survive the freeze: expected outputs, the IR interpreter,
native execution, and previous-generation comparisons have distinct jobs.
Capacity rules in a historical implementation are not promises about
today's compiler. Read the [architecture trust model](../ARCHITECTURE.md)
and [repository map](repository-map.md) for the current workflow.
