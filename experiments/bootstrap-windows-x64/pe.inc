/* Review-only GNU assembler listing. Offsets below are image-file offsets.
   The first 512 bytes are headers; raw and virtual section offsets differ. */
.macro headers
.Lpe\@:
  .short 0x5a4d
  .zero 58
  .long 64
  .long 0x00004550
  .short 0x8664, 2
  .long 0, 0, 0
  .short 240, 0x0022                  /* executable, large-address aware */
  .short 0x20b
  .byte 0, 0
  .long 0x1000, 0x200, 0x20000
  .long 0x1000, 0x1000
  .quad 0x140000000
  .long 0x1000, 0x200
  .short 6, 0, 0, 0, 6, 0
  .long 0, 0x24000, 0x200, 0
  .short 3, 0x0160                     /* console, NX, ASLR with high entropy */
  .quad 0x100000, 0x1000, 0x100000, 0x1000
  .long 0, 16
  .long 0, 0
  .long 0x2000, 40
  .zero 24                           /* directories 2 to 4 */
  .long 0x2120, 12                    /* relocation block: ABSOLUTE padding only */
  .zero 48                           /* directories 6 to 11 */
  .long 0x2080, 48
  .zero 24
  .ascii ".text\0\0\0"
  .long 0x1000, 0x1000, 0x1000, 0x200
  .long 0, 0, 0, 0x60000020           /* executable/readable, not writable */
  .ascii ".idata\0\0"
  .long 0x22000, 0x2000, 0x200, 0x1200
  .long 0, 0, 0, 0xc0000040           /* initialized, readable/writable, not executable */
  .fill 0x200 - (. - .Lpe\@), 1, 0
.endm

.macro imports
.Limp\@:
  .long 0x2040, 0, 0, 0x20c0, 0x2080
  .zero 20
  .fill 64 - (. - .Limp\@), 1, 0
  .quad 0x20d0, 0x20e0, 0x20f0, 0x2100, 0x2110, 0
  .fill 128 - (. - .Limp\@), 1, 0
  .quad 0x20d0, 0x20e0, 0x20f0, 0x2100, 0x2110, 0
  .fill 192 - (. - .Limp\@), 1, 0
  .asciz "KERNEL32.dll"
  .fill 208 - (. - .Limp\@), 1, 0
  .short 0
  .asciz "GetStdHandle"
  .fill 224 - (. - .Limp\@), 1, 0
  .short 0
  .asciz "ReadFile"
  .fill 240 - (. - .Limp\@), 1, 0
  .short 0
  .asciz "WriteFile"
  .fill 256 - (. - .Limp\@), 1, 0
  .short 0
  .asciz "ExitProcess"
  .fill 272 - (. - .Limp\@), 1, 0
  .short 0
  .asciz "GetLastError"
  .fill 288 - (. - .Limp\@), 1, 0
  .long 0x1000, 12
  .short 0, 0                         /* position-independent code needs no patch */
  .fill 512 - (. - .Limp\@), 1, 0
.endm

/* RVA 0x2000 is mapped from raw offset 0x1200, a delta of 0xe00.
   Keep this constant expressible to GNU as without link-time relocations. */
.set get_handle, 0x2080 - 0xe00
.set read_file,  0x2088 - 0xe00
.set write_file, 0x2090 - 0xe00
.set exit_proc,  0x2098 - 0xe00
.set input,       0x3000 - 0xe00
.set output,     0x14000 - 0xe00
.set symbols,    0x2400 - 0xe00
.set fixups,     0x2600 - 0xe00
.set in_handle,  0x2800 - 0xe00
.set out_handle, 0x2808 - 0xe00
.set in_end,     0x2810 - 0xe00
.set nr_symbols, 0x2818 - 0xe00
.set nr_fixups,  0x2820 - 0xe00
.set image_end,  0x2828 - 0xe00

/* GAS Intel syntax interprets bare absolute symbols in [rip+...] as
   displacements, not destinations. Use explicit PC-relative relocation-free
   operand encoding, with . at the start of the four encoded bytes. */
.macro mcall dest
  .byte 0xff, 0x15
  .long \dest - (. - image + 4)
.endm
.macro ptr reg, dest
  .ifc \reg,rsi
    .byte 0x48,0x8d,0x35
  .else
  .ifc \reg,rdi
    .byte 0x48,0x8d,0x3d
  .else
  .ifc \reg,r10
    .byte 0x4c,0x8d,0x15
  .else
  .ifc \reg,rax
    .byte 0x48,0x8d,0x05
  .else
    .error "unknown ptr register"
  .endif
  .endif
  .endif
  .endif
  .long \dest - (. - image + 4)
.endm
