# Darwin Intel scalar workspace

The private x86-64 stack and workspace register convention is identical
to the shared Linux and Windows scalar paths. The Darwin adapter uses
ordinary read/write and anonymous read/write memory mappings, carrying
negative errno and retrying interrupted I/O. Growth releases the old
mapping only after copying successfully; range and byte operations are
checked against actual used length. The Mach-O image never requests a
writable executable mapping.

workspace.s is a review listing, not a bootstrap input. The independent
development audit confirms its 484 native bytes exactly match the
generated compiler's runtime suffix. Native acceptance is performed on
a true macOS Intel runner; a Linux kernel-substitution oracle can test
the common instruction and workspace logic but cannot establish native
Darwin correctness.

The extended production transport uses the same checked workspace and
shared x86 activation-arena logic as Windows. Its additional 340-byte
production_io.s listing implements normal Darwin file operations,
read/write mappings, normalized stat (caller record unchanged on error),
and translation of the LC_MAIN argument registers to the compiler's
state and counted argv blocks. It is checked independently against the
generated suffix; no host assembly or new seed is required for replay.

The live production source normalization and three-generation tests are
shared with Apple Silicon. The Linux artifacts are independently
generated comparison outputs, not native cold-start inputs.

The Intel Darwin kernel may overwrite rdx with the second syscall result.
The buffered write loop therefore preserves its remaining length across
write. This distinction from Linux applies to both the hex root and seed.
