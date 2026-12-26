# asm0 — historical assembly fixtures

The original assembler that defined the first assembly-layer semantics has
been retired from the repository. The maintained assembler is
`compiler/as.zcr` (built as `zincar-as`), which supports the current ELF,
Mach-O and PE output layouts.

This directory keeps the small historical `.cas` samples used by the native
assembler and format suites:

- `hello.cas`
- `semi.cas`
- `sum.cas`

Run the current native coverage with `./bin/zincar test asm` or
`./bin/zincar test zincaras`.
