# hex1 stage

`hex1.hex` is raw hex0 input that builds the `hex1` Linux x86-64 binary
(855 bytes, SHA-256
`02aedd8acbd305eb04fb904c3b11e34b272128d2c6e5c243a82f6004e4cef241`).
`hex1.s` is a non-normative review listing; no build/test step invokes an
assembler.

Usage: `hex1 INPUT.hex1 OUTPUT`

Input accepts whitespace, `#` comments, two-hex-digit byte tokens, `:name`
label definitions at the current output offset, and `@name` references. Each
`@name` emits four little-endian bytes equal to `0x400000 + label_offset`.
Labels may be defined before or after their references. Output is created with
mode 0755. Limits: input < 128 KiB, at most 64 labels, names 1–15 bytes.
