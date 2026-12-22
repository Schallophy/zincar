# Dynamic arm64 hex1

The source is a regular file of annotated byte tokens and labels. The
native decoder uses source-sized input and label storage, measures output
before allocating it, and opens the output only after validating names
and relocations. This removes the predecessor's fixed input, label-count,
and label-name ceilings. File size, checked arithmetic, native memory
availability, and instruction encodings remain real representational limits.

Existing hex1 syntax is preserved: two hexadecimal byte digits, `#`
comments, `:name` definitions and `@name` (64-bit little-endian
`0x100000000 + offset`) references. The existing as0 pre-sign image
is reproduced exactly.

For AArch64 instruction sources, these additional four-byte tokens encode
a base instruction word (eight hexadecimal digits in normal integer order)
with a zero relocation field:

- `B14000000:target` / `B94000000:target`: B / BL signed imm26.
- `C54000000:target`, `CB4000000:target`: B.cond / CBZ-CBNZ signed imm19.
- `A10000001:target`: ADR signed imm21, preserving the destination register.

The decoder validates opcode form, clear immediate fields, alignment of
branch instructions/targets, range and label resolution. It rejects
duplicate or undefined labels and emits no output file for malformed
source. Relative instruction offsets use byte positions in the raw
payload, so the same ARM64 instruction representation can be placed in
Mach-O or ELF without changing the fixups.
