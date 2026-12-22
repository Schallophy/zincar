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

## Shared arm64 scalar emission

The same compiler accepts an explicit `ZCRA` framed-source transport for
experimental Darwin AArch64 raw payloads. It shares source parsing, module
resolution, lexical scopes, binding analysis and two-pass code layout with
the Linux x86-64 path. The architecture seam selects scalar encodings,
frame layout, call and branch relocation and the raw Darwin exit stub.
The audited `image0` separately packages the payload. The compiler does
not claim a native Darwin runtime yet: raw runtime calls, allocations,
strings and division are rejected before writing an image. The three
source fixtures are built by the initial compiler and self-built generations,
compared between two independent Linux replays and executed on native
Apple Silicon. Their machine code is not a tracked anchor.
