# Darwin Intel scalar workspace

The private x86-64 stack and workspace register convention is identical
to the shared Linux and Windows scalar paths. The Darwin adapter uses
ordinary read/write and anonymous read/write memory mappings, carrying
negative errno and retrying interrupted I/O. Growth releases the old
mapping only after copying successfully; range and byte operations are
checked against actual used length. The Mach-O image never requests a
writable executable mapping.

workspace.s is a review listing, not a bootstrap input. The independent
development audit confirms its 482 native bytes exactly match the
generated compiler's runtime suffix. Native acceptance is performed on
a true macOS Intel runner; a Linux kernel-substitution oracle can test
the common instruction and workspace logic but cannot establish native
Darwin correctness.
