# Zincar-authored scalar bootstrap compiler

The small predecessor compile0 builds `compile1.zcr` and its entry wrapper
`main.zcr`. Compile1 processes the same sources as separate framed modules
to produce compile2, which recompiles itself twice with byte-identical
results. The native source driver then reads explicit source files using
the adapted production input reader; it reproduces both the driver and
compiler bytes.

The subset includes typed i64 scalar operations, named modules and public
exports, scoped bindings and loops, control flow, static strings as raw
addresses within explicit unsafe scopes, and the explicit raw primitives
required by the source adapters. It is intentionally not a full public
language implementation. Wider types, aggregate literals, and legacy
syntax are not silently accepted. The production source bridge adapts the
historical scalar source implementation once; the production compiler
subsequently compiles the actual live source and verifies a fixed point.

The input reader in `asm_input.zcr` is the audited explicit-module/unsafe
migration of the production source at
`c0c41e4afc20a714a422f7d9bd31fa8dc88a31e8`
(blob `6f95a5b3ec6cbcdf0e4eb747e7375c55669c14d3`). Its growth, read,
release, and error handling algorithms are retained.
