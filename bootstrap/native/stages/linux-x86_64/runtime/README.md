# Linux x86-64 checked workspace

The standalone review listing contains the same 644 bytes shared by the
restricted native seed and the shared compiler: ordinary checked input,
output, buffer growth and range operations. It is derived from the former
compile0 workspace, but it is not a compiler stage or a bootstrap input.
The independent development audit reassembles it and compares the literal
seed's annotated runtime region, allowing the older assembler/compiler
predecessors to be retired without losing the workspace review source.
