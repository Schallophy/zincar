# as0 stage (macOS arm64)

`as0.hex1` is a hex1-format pre-sign Mach-O image for the minimal AArch64
assembler `as0` (16448 bytes, SHA-256
`d843ccc6e1c2658d4d31c74b873d94b30e144bca6a29d9b8ceb20e1f2c2a475e`), built by
`hex1`: `hex1 bootstrap/stages/macos-aarch64/assembler/as0.hex1 as0`.
`as0.s` is a non-normative assembly listing.

Usage: `as0 INPUT.s OUTPUT`

Supported subset:

- labels (`name:`) and `;` / `//` comments outside strings;
- `.text`, `.data`, `.globl`/`.global` (the symbol argument is accepted and
  ignored; `_start` is still required as a code label);
- `mov xN, #imm` with 0 <= imm <= 65535 (encoded as `movz xN, #imm`);
- `adr xN, label` (PC-relative signed 21-bit offset; label may be in
  `.text` or `.data` within the same image);
- `svc #imm` with 0 <= imm <= 65535 (the example uses `#0x80`);
- `.ascii "..."` with `\n`, `\0`, `\t`, `\r`, `\\`, `\"` in `.text` or
  `.data`;
- dynamic Mach-O fixed layout: 696-byte header/load commands
  (15 commands, 16-byte zero slot for `LC_CODE_SIGNATURE`, `LC_MAIN`,
  `LC_LOAD_DYLINKER`, `LC_LOAD_DYLIB(libSystem)`, empty dyld chained-fixups
  metadata), `__TEXT` page 16 KiB at base `0x100000000`.

The output is written with mode 0755 as **pre-sign** bytes (16448 bytes,
deterministic); `/usr/bin/codesign --force --sign - --timestamp=none` is
required before execution on macOS arm64. Syntax errors, unknown
mnemonics/registers, out-of-range immediates and missing `_start` exit 1; no
valid Mach-O is left behind. `example.s` prints `hello, arm64\n` and exits
42; its pre-sign SHA-256 is
`b5bdfb1c7565a6a628e17369109cf56585ee70217cc9ade43d2aac92ed860c71`.

Limits: input < 64 KiB, code < 8 KiB, data < 4 KiB, at most 64 labels and 128
`adr` fixups. This is not a general AArch64 assembler: other instructions,
branch/load/store forms, `w` registers, `adrp/add`, literal pools and
relocations are not implemented.
