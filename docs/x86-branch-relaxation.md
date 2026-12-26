# Opt-in x86-64 short branches

`zincar-as program.s --target=linux-x86_64 --relax-branches > program`
can reduce the code size of standalone x86-64 outputs. The option also supports
`macos-x86_64` and `windows-x86_64`. It is off by default; legacy output and
all frozen tools continue to use the existing long encodings.

The assembler first measures the ordinary layout. Only direct `jmp` and
conditional branches to plain, resolved text labels may shrink. Numeric
targets and targets in data or read-only data keep their long encodings.
Symbol-dependent padding (including an integer-looking label that shadows a
literal) disables relaxation. Alignment directives are not introduced by this
option. Different targets retain their existing header, section, relocation
and padding rules.

A bounded, monotone plan works from jump positions and prefix sums: shortening
a branch can only reduce the distance between another eligible branch and its
target. The assembler recomputes the final layout, validates every selected
displacement and falls back to long encodings if the plan does not converge
or the replay cannot be verified. The plan does not change the signed 8-bit
range of a short displacement: −128 through 127, relative to the next byte
after the whole instruction.

## Sample tradeoff

Nine interleaved runs per mode on one Linux x86-64 host, using the same native
assembler executable with an unchanged input and stdout redirected. Timing is
median wall time, not a performance guarantee.

| Input | Image bytes, default → relaxed | Assembly time, default → relaxed |
| --- | ---: | ---: |
| Compiler self-build assembly (3,935,884 bytes) | 979,990 → 937,080 | 831 → 1,505 ms |
| Assembler self-build assembly (881,678 bytes) | 220,288 → 211,571 | 169 → 279 ms |

Both compiler images emitted identical assembly for the same test program. The
additional layout work makes this a size option, not a faster default build.

`./bin/zincar test asm` and the native `asm`/`zincaras` suites check the three
image formats, displacement boundaries in both directions, cascading shrinks,
numeric and cross-section jumps, final data and relocation addresses, stack
metadata and native process execution on an x86-64 host.
