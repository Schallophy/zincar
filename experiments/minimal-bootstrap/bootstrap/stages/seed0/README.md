# Restricted portable seed compiler

The native Darwin AArch64 seed is literal instruction bytes in
`arm64-darwin.hex1` (41,340 bytes decoded). It is not a frozen copy of
the full compiler. The portable restricted frontend in `seed0.zcr` and
`main.zcr` is its readable source; the target-specific instruction
emission and checked native I/O block are at the backend boundary.
No historical compiler binary is necessary for the native cold replay.

The token and declaration registries use input-derived, checked storage.
The seed supports modern typed scalar declarations, named modules and
explicit public imports, locals, scoped blocks, function calls, integer
operations and control flow needed to build the actual shared compiler.
Unsupported syntax fails before output is written. It is deliberately
not an independent implementation of the entire Zincar language.

## Replay and audit

On Apple Silicon:

    sh experiments/minimal-bootstrap/tests/replay_seed0_macos_arm64.sh

The test starts twice from the native hex0 literal, decodes hex1, builds
image0 and the restricted seed, builds the actual shared compiler source,
then rebuilds that source twice. It also recompiles the seed source
with the resulting compiler and compares every instruction byte against
the literal seed. The only platform trust boundary is the ordinary
macOS system code-signing tool for the executable images.

On Linux x86-64:

    sh experiments/minimal-bootstrap/tests/replay.sh

The independent Linux root rebuilds the ARM64 seed from the same
portable source with three generations of the scalar compiler and
compares every byte with the literal seed, including the shared runtime.
The ARM64 function map comes from the scalar compiler's explicit ZCRD
review transport and is compared with the names/offsets in the hex
comments. This map is not an input to code generation. Each region
starts at the indicated raw image offset; words are little-endian.
The source and map make instruction review tractable without storing
a second executable or a redundant large disassembly. Reproducibility
is evidence of consistency, not a proof of freedom from malicious
compiler behavior.

The cold replay also builds the shared source adapters as native
programs and compiles the exact live production compiler and assembler
sources. It verifies byte-identical native production generations and
runs the standard samples. No old production anchor is used for this
experiment; the default installation path remains unchanged.
