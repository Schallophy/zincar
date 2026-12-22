# Linux x86-64 as1

The normative input is `as1.hex1` (2,378 decoded bytes). A cold replay
loads it using the freshly built `hex1`. It is not produced by `as0`;
both assemblers are directly loaded from separately auditable hex texts.

`as1.s` is the review and authoring listing, adapted from `as0.s`.
An author may assemble its relocation-free `.text` offline and place it
after the same 120-byte ELF template used by as0. The template's
`p_filesz` and `p_memsz` are set to the combined length. No authoring
tools run during replay.

In addition to as0's hello/semi subset, as1 supports:

- `call`, `jmp`, `jz`, and `jnz` with rel32 fixups to code labels;
- `ret` and `.byte N` with one decimal byte per directive;
- rejection of duplicate labels, missing labels, and branches to data;
- output creation only after all source and label checks pass.

The assembler grows source storage on demand and reserves its symbol and
fixup tables after reading the source, so it does not inherit as0's 64 KiB
source ceiling. Code and data storage are independently sized from the
source length (the maximum expansion is two bytes per source byte). The
remaining range checks come from its rel32 and 32-bit absolute format.
The compiler it produces uses separate streamed input and growable output.
