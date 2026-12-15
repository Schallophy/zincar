.text
.globl _start
_start:
    mov x0, #30
    bl _macho_fixture_step
    mov x20, x0
    mov x0, #1
    adrp x1, .str_macho_message@PAGE
    add x1, x1, .str_macho_message@PAGEOFF
    mov x2, #4
    mov x16, #4
    svc #0x80
    mov x0, x20
    mov x16, #1
    svc #0x80
.data
.p2align 3
.str_macho_message:
    .ascii "ARM\n"
