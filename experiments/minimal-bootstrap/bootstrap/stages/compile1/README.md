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
The audited `image0` separately packages the payload. The independent Darwin cold replay now also uses checked native primitives
to construct the production compiler from the live source. The three
source fixtures are built by the initial compiler and self-built generations,
compared between two independent Linux replays and executed on native
Apple Silicon. Their machine code is not a tracked anchor.

The Darwin workspace implementation provides all ten checked
`bootstrap_io` functions with dynamic read/write storage, normal process
I/O and no executable-memory allocation. The Linux root builds the
actual shared compiler source for ARM64 as a temporary cross-seed.
Native Apple Silicon then rebuilds that same source twice and compares
the entire emitted body, plus a source-generated control fixture.
This proves a native fixed point but not a cold chain starting from
the macOS hex root alone.

The Darwin bridge includes explicit unsafe memory/OS operations, relocatable
string addresses and signed division with invalid-divisor traps. Large
internal allocation ranges are dynamically mapped per activation, with
cleanup before every return, rather than depending on the OS's actual stack
limit. Smaller allocations and scalar locals retain the stack path.

## Shared x86-64 Windows scalar emission

ZCRW selects the same private x86-64 scalar ABI and existing parser with
a checked Windows workspace and PE-specific process entry. ZCRM selects
the same layout and emits an auditable offset map. The source-written PE
image adapter wraps raw output; the portable Windows seed bundles that
adapter rather than requiring a second frozen executable. Native scalar
fixed points and the production source bridge are distinct milestones.

ZCRX is the Windows production transport; it adds the audit-listed native
file/argument/memory adapter needed by the shared source conversion tools
and live compiler. Windows uses activation-owned mappings for large
explicit allocations and a stack probe for remaining frame storage.
The smaller scalar transport is unchanged. The native Windows
production replay compares three compiler generations and an assembler
rebuild and independently generated Linux-cross PE bytes.

## Darwin Intel scalar target

ZCRI and ZCRJ select raw Intel Mach-O scalar code and its review map.
Scalar encoding, private ABI and frontend are the same as the existing
x86 targets. The Darwin-specific checked workspace uses the native
Darwin syscall error convention; the common source Mach-O writer is
shared with ARM64. The Intel production OS primitive and argument
adapter is not part of the scalar transport.

ZCRT is the Intel production transport. It reuses the scalar frontend,
x86 encoder, activation-owned mapped frames and stack probe from the
Windows extended transport. Only Darwin's native ABI adapter differs.
The shared macOS production replay compiles live compiler/assembler
sources, compares three native compiler generations and an assembler
rebuild, and compares independent Linux-cross Mach-O artifacts. Actual
native runner acceptance is mandatory.
