# as0 stage

`as0.hex1` is a complete hex1-format ELF64 Linux x86-64 image for the minimal
`.cas` assembler `as0` (1769 bytes, SHA-256
`dc795955b0ecc16918f006904b13bd0d19f049eede2ea511bbd489e2c897857f`).
It is built only by `hex1`: `hex1 bootstrap/stages/assembler/as0.hex1 as0`.
`as0.s` is a non-normative assembly listing; no bootstrap step invokes Clang
or any other assembler.

Usage: `as0 INPUT.cas OUTPUT`

Supported subset:

- labels (`name:`) and `;`/`#` comments outside strings;
- `mov <r32>, <decimal immediate|label>` for `eax/ecx/edx/ebx/esp/ebp/esi/edi`;
  labels resolve to `0x400000 + 120 + section offset` (code, or data after code);
- `xor <r32>, <r32>`;
- `syscall`;
- `.data` and `.ascii "..."` with `\n`, `\0`, `\t`, `\r`, `\\`, `\"`;
- 120-byte ELF64 header + single PT_LOAD R+X segment at `0x400000`, file/data
  offset base 120.

Implementation limits: input < 64 KiB, code < 8 KiB, data < 4 KiB, at most 64
labels, label names 1–15 bytes, at most 128 label fixups.

Pinned checks: `asm0/hello.cas` must produce the 164 bytes / SHA-256 of
`seed0/hello`; `asm0/semi.cas` must match `asm0/zincaras.py` byte-for-byte
(177 bytes, `bc3415c72d8b47581d5a6f6181785ffd16d41119bbcd980c6aca9387b586646c`).
Jumps, calls, stack ops, arithmetic, 64-bit encodings and `sum.cas` are not yet
supported (see
`../../root/x86_64-linux/README.md` for overall gaps).
