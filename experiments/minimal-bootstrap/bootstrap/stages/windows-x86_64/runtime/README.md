# Shared x86-64 checked workspace runtime

The scalar predecessor recognizes a framed ZCRW transport. It uses the
existing x86-64 expression, branch, frame, function and checked memory
encoders, with a small PE-specific entry and ordinary Windows calls for
the ten bootstrap_io operations. The r12 register points to the image
writer's IAT, and r13/r14/r15 preserve the same workspace base, used length
and capacity as Linux. Helper calls align the stack and reserve Win64
shadow space. Doubling growth is checked and uses read/write VirtualAlloc
and VirtualFree, with no fixed source capacity. Reads normalize disk and
pipe EOF; output advances by the actual written byte count.

workspace.s is a readable audit listing, not an input to cold builds.
compile1 contains the exact emitted instruction bytes. A development
oracle may assemble the listing and compare the resulting text to the
637-byte runtime suffix of a cross-generated compiler, but no host
assembler is used in the bootstrap replay.

The Linux cold chain reconstructs the scalar compiler, PE writer and
restricted seed. Native Windows replays start from the audited hex0 root,
build the native scalar compiler and source adapters, and compile the
current production source. Independent cross-produced PE images are used
only for comparison after the native fixed points. In scalar-only ZCRW,
OS-specific raw calls and nonzero-arity entry are rejected rather than
being lowered to Linux syscalls.

ZCRX extends the internal scalar transport for the actual production
source adapters. production_io.s is the audit listing for the 1,680-byte
ordinary Win32 adapter. Raw calls are available only in explicit unsafe
source. File operations use dynamically measured Unicode paths, binary
standard handles and the existing normalized file metadata record.
The entry adapter constructs the UTF-8 argv block from CommandLineToArgvW
and supplies a zero-filled compiler state and empty environment sentinel.
It does not access an inherited environment. Large explicit allocation
ranges are mapped per activation; ordinary stack space is committed
page by page on the way down. Both are storage strategies, not arbitrary
compiler size limits. The compiler cleans up mapped ranges on returns.

The regular ZCRW transport and seed retain the smaller checked workspace
runtime; there is no separately frozen production adapter executable.
