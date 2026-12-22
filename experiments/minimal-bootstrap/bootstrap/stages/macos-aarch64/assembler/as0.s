# Reference assembly listing (non-normative) for the macOS arm64 as0 stage.
# The normative bootstrap input is as0.hex1; no step or test invokes an assembler on this file.
.text
.globl _start
_start:
    cmp x0, #3
    b.ne usage
    mov x19, x1
    ldr x0, [x19, #8]
    mov x1, #0
    mov x2, #0
    mov x16, #5
    svc #0x80
    b.cs fail
    mov x20, x0
    ldr x0, [x19, #16]
    mov x1, #0x601
    mov x2, #0x1ed
    mov x16, #5
    svc #0x80
    b.cs fail
    mov x23, x0
    sub sp, sp, #0x14000
    sub sp, sp, #0x600
    mov x19, sp
    mov x22, #0
read_loop:
    mov x9, #0x10000
    cmp x22, x9
    b.hs fail
    mov x0, x20
    add x1, x19, x22
    mov x2, #0x10000
    sub x2, x2, x22
    mov x16, #3
    svc #0x80
    b.cs fail
    cbz x0, read_done
    add x22, x22, x0
    b read_loop
read_done:
    add x21, x19, x22
    mov x20, x19
    mov x22, #0
    mov x24, #0
    mov x25, #0
    add x27, x19, #0x13, lsl #12
    add x28, x27, #0x800
    add x26, x19, #0x14, lsl #12
    add x26, x26, #0x500
    str wzr, [x26]
    str wzr, [x26, #4]
    mov w9, #-1
    str w9, [x26, #8]
parse_loop:
    bl next_token
    cbz x12, parse_done
    sub x9, x12, #1
    ldrb w9, [x11, x9]
    cmp w9, #58
    b.eq do_label
    ldrb w9, [x11]
    cmp w9, #46
    b.eq try_directive
    cmp w9, #109
    b.eq try_mov
    cmp w9, #97
    b.eq try_adr
    cmp w9, #115
    b.eq try_svc
    b fail
try_directive:
    cmp x12, #5
    b.ne dir_globl
    ldrb w9, [x11, #1]
    cmp w9, #116
    b.eq dir_text
    cmp w9, #100
    b.eq dir_data
    b fail
dir_text:
    ldrb w9, [x11, #2]
    cmp w9, #101
    b.ne fail
    ldrb w9, [x11, #3]
    cmp w9, #120
    b.ne fail
    ldrb w9, [x11, #4]
    cmp w9, #116
    b.ne fail
    mov x25, #0
    b parse_loop
dir_data:
    ldrb w9, [x11, #2]
    cmp w9, #97
    b.ne fail
    ldrb w9, [x11, #3]
    cmp w9, #116
    b.ne fail
    ldrb w9, [x11, #4]
    cmp w9, #97
    b.ne fail
    mov x25, #1
    b parse_loop
dir_globl:
    cmp x12, #6
    b.eq dir_globl6
    cmp x12, #7
    b.eq dir_globl7
    b dir_ascii
dir_globl6:
    ldrb w9, [x11, #1]
    cmp w9, #97
    b.eq dir_ascii
    cmp w9, #103
    b.ne fail
    ldrb w9, [x11, #2]
    cmp w9, #108
    b.ne fail
    ldrb w9, [x11, #3]
    cmp w9, #111
    b.ne fail
    ldrb w9, [x11, #4]
    cmp w9, #98
    b.ne fail
    ldrb w9, [x11, #5]
    cmp w9, #108
    b.ne fail
    b skip_symbol_directive
dir_globl7:
    ldrb w9, [x11, #1]
    cmp w9, #103
    b.ne dir_ascii
    ldrb w9, [x11, #2]
    cmp w9, #108
    b.ne fail
    ldrb w9, [x11, #3]
    cmp w9, #111
    b.ne fail
    ldrb w9, [x11, #4]
    cmp w9, #98
    b.ne fail
    ldrb w9, [x11, #5]
    cmp w9, #97
    b.ne fail
    ldrb w9, [x11, #6]
    cmp w9, #108
    b.ne fail
    b skip_symbol_directive
dir_ascii:
    cmp x12, #6
    b.ne fail
    ldrb w9, [x11, #1]
    cmp w9, #97
    b.ne fail
    ldrb w9, [x11, #2]
    cmp w9, #115
    b.ne fail
    ldrb w9, [x11, #3]
    cmp w9, #99
    b.ne fail
    ldrb w9, [x11, #4]
    cmp w9, #105
    b.ne fail
    ldrb w9, [x11, #5]
    cmp w9, #105
    b.ne fail
    bl parse_string
    b parse_loop
skip_symbol_directive:
    bl next_token
    cbz x12, fail
    b parse_loop
try_mov:
    cmp x12, #3
    b.ne fail
    ldrb w9, [x11, #1]
    cmp w9, #111
    b.ne fail
    ldrb w9, [x11, #2]
    cmp w9, #118
    b.ne fail
    bl next_token
    cbz x12, fail
    bl parse_reg
    bl next_token
    cbz x12, fail
    bl parse_number
    mov x9, #0xffff
    cmp x14, x9
    b.hi fail
    lsl x14, x14, #5
    mov x9, #0xd2800000
    orr x14, x14, x9
    orr x14, x14, x13
    bl emit_word
    b parse_loop
try_adr:
    cmp x12, #3
    b.ne fail
    ldrb w9, [x11, #1]
    cmp w9, #100
    b.ne fail
    ldrb w9, [x11, #2]
    cmp w9, #114
    b.ne fail
    bl next_token
    cbz x12, fail
    bl parse_reg
    bl next_token
    cbz x12, fail
    ldr w9, [x26, #4]
    cmp w9, #128
    b.hs fail
    lsl x10, x9, #4
    add x10, x28, x10
    str x11, [x10]
    str w12, [x10, #8]
    str w22, [x10, #12]
    add w9, w9, #1
    str w9, [x26, #4]
    mov x14, #0x10000000
    orr x14, x14, x13
    bl emit_word
    b parse_loop
try_svc:
    cmp x12, #3
    b.ne fail
    ldrb w9, [x11, #1]
    cmp w9, #118
    b.ne fail
    ldrb w9, [x11, #2]
    cmp w9, #99
    b.ne fail
    bl next_token
    cbz x12, fail
    bl parse_number
    mov x9, #0xffff
    cmp x14, x9
    b.hi fail
    lsl x14, x14, #5
    movz x9, #0xd400, lsl #16
    movk x9, #1
    orr x14, x14, x9
    bl emit_word
    b parse_loop
do_label:
    sub x12, x12, #1
    cbz x12, fail
    cmp x12, #15
    b.hi fail
    ldr w9, [x26]
    cmp w9, #64
    b.hs fail
    lsl x10, x9, #5
    add x10, x27, x10
    stp xzr, xzr, [x10]
    mov x13, #0
dl_copy:
    cmp x13, x12
    b.hs dl_done
    ldrb w14, [x11, x13]
    strb w14, [x10, x13]
    add x13, x13, #1
    b dl_copy
dl_done:
    mov x14, x22
    cbnz x25, dl_data
    b dl_store
dl_data:
    mov x14, x24
dl_store:
    str w14, [x10, #16]
    str w12, [x10, #20]
    str w25, [x10, #24]
    add w9, w9, #1
    str w9, [x26]
    ; check whether label is _start
    cmp x12, #6
    b.ne parse_loop
    ldrb w14, [x11]
    cmp w14, #95
    b.ne parse_loop
    ldrb w14, [x11, #1]
    cmp w14, #115
    b.ne parse_loop
    ldrb w14, [x11, #2]
    cmp w14, #116
    b.ne parse_loop
    ldrb w14, [x11, #3]
    cmp w14, #97
    b.ne parse_loop
    ldrb w14, [x11, #4]
    cmp w14, #114
    b.ne parse_loop
    ldrb w14, [x11, #5]
    cmp w14, #116
    b.ne parse_loop
    cbnz x25, fail
    str w22, [x26, #8]
    b parse_loop
parse_done:
    ; resolve ADR fixups
    mov x20, x28
    ldr w21, [x26, #4]
    cbz w21, resolve_done
resolve_loop:
    ldr x11, [x20]
    ldr w12, [x20, #8]
    bl find_symbol
    ldr w13, [x20, #12]
    ldr w14, [x10, #16]
    ldr w15, [x10, #24]
    cbz w15, rs_code
    add x14, x14, x22
rs_code:
    sub x14, x14, x13
    mov x15, #0x100000
    add x15, x14, x15
    mov x17, #0x200000
    cmp x15, x17
    b.hs fail
    add x17, x19, #0x10, lsl #12
    add x17, x17, x13
    ldr w16, [x17]
    ubfx w16, w16, #0, #5
    ubfx w17, w14, #0, #2
    lsl w17, w17, #29
    orr w16, w16, w17
    ubfx w15, w14, #2, #19
    lsl w15, w15, #5
    orr w16, w16, w15
    mov w15, #0x10000000
    orr w16, w16, w15
    add x17, x19, #0x10, lsl #12
    add x17, x17, x13
    str w16, [x17]
    add x20, x20, #16
    subs w21, w21, #1
    b.ne resolve_loop
resolve_done:
    mov w9, #-1
    ldr w10, [x26, #8]
    cmp w10, w9
    b.eq fail
    ; copy 696-byte header template to HDR stack area
    adr x1, header_template
    add x10, x19, #0x14, lsl #12
    mov x11, #87
copy_hdr:
    ldr x9, [x1], #8
    str x9, [x10], #8
    subs x11, x11, #1
    b.ne copy_hdr
    ; patch section size at HDR+216
    add x9, x22, x24
    add x10, x19, #0x14, lsl #12
    add x10, x10, #216
    str x9, [x10]
    ; patch LC_MAIN entryoff at HDR+576
    ldr w11, [x26, #8]
    add x11, x11, #696
    add x10, x19, #0x14, lsl #12
    add x10, x10, #576
    str x11, [x10]
    ; write header (696 bytes)
    add x1, x19, #0x14, lsl #12
    mov x2, #696
    mov x20, x2
    mov x0, x23
    mov x16, #4
    svc #0x80
    b.cs fail
    cmp x0, x20
    b.ne fail
    ; write code
    add x1, x19, #0x10, lsl #12
    mov x2, x22
    mov x20, x2
    mov x0, x23
    mov x16, #4
    svc #0x80
    b.cs fail
    cmp x0, x20
    b.ne fail
    ; write data
    add x1, x19, #0x12, lsl #12
    mov x2, x24
    mov x20, x2
    mov x0, x23
    mov x16, #4
    svc #0x80
    b.cs fail
    cmp x0, x20
    b.ne fail
    ; zero 512-byte buffer at ZERO area
    add x28, x19, #0x14, lsl #12
    add x28, x28, #0x300
    mov x10, x28
    mov x11, #32
zero_buf:
    stp xzr, xzr, [x10], #16
    subs x11, x11, #1
    b.ne zero_buf
    mov x27, #16384
    sub x27, x27, #696
    sub x27, x27, x22
    sub x27, x27, x24
    cbz x27, zero_done
zero_loop:
    mov x24, #512
    cmp x27, x24
    b.hs zero_write
    mov x24, x27
zero_write:
    mov x1, x28
    mov x2, x24
    mov x20, x2
    mov x0, x23
    mov x16, #4
    svc #0x80
    b.cs fail
    cmp x0, x20
    b.ne fail
    sub x27, x27, x24
    cbz x27, zero_done
    b zero_loop
zero_done:
    adr x1, meta_template
    mov x2, #64
    mov x20, x2
    mov x0, x23
    mov x16, #4
    svc #0x80
    b.cs fail
    cmp x0, x20
    b.ne fail
    mov x0, #0
    b exit
usage:
    mov x0, #2
    b exit
fail:
    mov x0, #1
exit:
    mov x16, #1
    svc #0x80
next_token:
nt_loop:
    cmp x20, x21
    b.hs nt_end
    ldrb w9, [x20]
    cmp w9, #32
    b.ls nt_adv
    cmp w9, #44
    b.eq nt_adv
    cmp w9, #59
    b.eq nt_comment
    cmp w9, #47
    b.ne nt_start
    add x10, x20, #1
    cmp x10, x21
    b.hs nt_start
    ldrb w10, [x20, #1]
    cmp w10, #47
    b.eq nt_comment
    b nt_start
nt_adv:
    add x20, x20, #1
    b nt_loop
nt_comment:
    add x20, x20, #1
nt_cloop:
    cmp x20, x21
    b.hs nt_end
    ldrb w9, [x20]
    cmp w9, #10
    b.eq nt_adv
    add x20, x20, #1
    b nt_cloop
nt_start:
    mov x11, x20
nt_scan:
    cmp x20, x21
    b.hs nt_done
    ldrb w9, [x20]
    cmp w9, #32
    b.ls nt_done
    cmp w9, #44
    b.eq nt_done
    cmp w9, #59
    b.eq nt_done
    add x20, x20, #1
    b nt_scan
nt_done:
    sub x12, x20, x11
    ret
nt_end:
    mov x12, #0
    ret
parse_reg:
    cmp x12, #2
    b.lo fail
    cmp x12, #3
    b.hi fail
    ldrb w9, [x11]
    cmp w9, #120
    b.ne fail
    mov x13, #0
    mov x14, #1
pr_loop:
    cmp x14, x12
    b.hs pr_done
    ldrb w9, [x11, x14]
    sub w9, w9, #48
    cmp w9, #9
    b.hi fail
    mov x15, #10
    mul x13, x13, x15
    add x13, x13, x9
    add x14, x14, #1
    b pr_loop
pr_done:
    cmp x13, #30
    b.hi fail
    ret
parse_number:
    cmp x12, #2
    b.lo fail
    ldrb w9, [x11]
    cmp w9, #35
    b.ne fail
    mov x14, #0
    mov x16, #10
    mov x15, #1
    cmp x12, #3
    b.lo pnum_loop
    ldrb w9, [x11, #1]
    cmp w9, #48
    b.ne pnum_loop
    ldrb w9, [x11, #2]
    cmp w9, #120
    b.eq pnum_hex
    cmp w9, #88
    b.ne pnum_loop
pnum_hex:
    mov x16, #16
    mov x15, #3
pnum_loop:
    cmp x15, x12
    b.lo pnum_more
    cmp x15, #1
    b.eq fail
    cmp x16, #16
    b.ne pnum_ret
    cmp x15, #3
    b.eq fail
    b pnum_ret
pnum_more:
    ldrb w17, [x11, x15]
    sub w9, w17, #48
    cmp w9, #9
    b.ls pnum_digit
    cmp x16, #16
    b.ne fail
    cmp w17, #97
    b.lo pnum_up
    cmp w17, #102
    b.hi pnum_up
    sub w9, w17, #87
    b pnum_digit
pnum_up:
    cmp w17, #65
    b.lo fail
    cmp w17, #70
    b.hi fail
    sub w9, w17, #55
pnum_digit:
    mul x14, x14, x16
    add x14, x14, x9
    add x15, x15, #1
    b pnum_loop
pnum_ret:
    ret
parse_string:
ps_skip:
    cmp x20, x21
    b.hs fail
    ldrb w9, [x20]
    cmp w9, #32
    b.eq ps_sp
    cmp w9, #9
    b.eq ps_sp
    b ps_expect
ps_sp:
    add x20, x20, #1
    b ps_skip
ps_expect:
    cmp w9, #34
    b.ne fail
    add x20, x20, #1
ps_loop:
    cmp x20, x21
    b.hs fail
    ldrb w14, [x20]
    add x20, x20, #1
    cmp w14, #34
    b.eq ps_done
    cmp w14, #92
    b.ne ps_emit
    cmp x20, x21
    b.hs fail
    ldrb w15, [x20]
    add x20, x20, #1
    cmp w15, #110
    b.eq ps_n
    cmp w15, #48
    b.eq ps_zero
    cmp w15, #116
    b.eq ps_t
    cmp w15, #114
    b.eq ps_r
    cmp w15, #92
    b.eq ps_lit
    cmp w15, #34
    b.eq ps_lit
    b fail
ps_n:
    mov w14, #10
    b ps_emit
ps_zero:
    mov w14, #0
    b ps_emit
ps_t:
    mov w14, #9
    b ps_emit
ps_r:
    mov w14, #13
    b ps_emit
ps_lit:
    mov w14, w15
    b ps_emit
ps_emit:
    cbnz x25, ps_emit_data
    mov x9, #0x2000
    cmp x22, x9
    b.hs fail
    add x15, x19, #0x10, lsl #12
    add x15, x15, x22
    strb w14, [x15]
    add x22, x22, #1
    b ps_loop
ps_emit_data:
    mov x9, #0x1000
    cmp x24, x9
    b.hs fail
    add x15, x19, #0x12, lsl #12
    add x15, x15, x24
    strb w14, [x15]
    add x24, x24, #1
    b ps_loop
ps_done:
    ret
find_symbol:
    mov x13, #0
fs_loop:
    ldr w9, [x26]
    cmp x13, x9
    b.hs fail
    lsl x9, x13, #5
    add x10, x27, x9
    ldr w9, [x10, #20]
    cmp w9, w12
    b.ne fs_next
    mov x14, #0
fs_cmp:
    cmp x14, x12
    b.hs fs_found
    ldrb w15, [x10, x14]
    ldrb w16, [x11, x14]
    cmp w15, w16
    b.ne fs_next
    add x14, x14, #1
    b fs_cmp
fs_found:
    ret
fs_next:
    add x13, x13, #1
    b fs_loop
emit_word:
    mov x9, #0x2000
    cmp x22, x9
    b.hs fail
    add x15, x19, #0x10, lsl #12
    add x15, x15, x22
    str w14, [x15]
    add x22, x22, #4
    ret
header_template:
    .byte 0xcf, 0xfa, 0xed, 0xfe, 0x0c, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00
    .byte 0x02, 0x00, 0x00, 0x00, 0x0f, 0x00, 0x00, 0x00, 0x88, 0x02, 0x00, 0x00
    .byte 0x85, 0x00, 0x20, 0x00, 0x00, 0x00, 0x00, 0x00, 0x19, 0x00, 0x00, 0x00
    .byte 0x48, 0x00, 0x00, 0x00, 0x5f, 0x5f, 0x50, 0x41, 0x47, 0x45, 0x5a, 0x45
    .byte 0x52, 0x4f, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x19, 0x00, 0x00, 0x00
    .byte 0x98, 0x00, 0x00, 0x00, 0x5f, 0x5f, 0x54, 0x45, 0x58, 0x54, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x01, 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x05, 0x00, 0x00, 0x00, 0x05, 0x00, 0x00, 0x00
    .byte 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x5f, 0x5f, 0x74, 0x65
    .byte 0x78, 0x74, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x5f, 0x5f, 0x54, 0x45, 0x58, 0x54, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0xb8, 0x02, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0xb8, 0x02, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x04, 0x00, 0x80, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x19, 0x00, 0x00, 0x00, 0x48, 0x00, 0x00, 0x00
    .byte 0x5f, 0x5f, 0x4c, 0x49, 0x4e, 0x4b, 0x45, 0x44, 0x49, 0x54, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00
    .byte 0x00, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x01, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x34, 0x00, 0x00, 0x80, 0x10, 0x00, 0x00, 0x00
    .byte 0x00, 0x40, 0x00, 0x00, 0x38, 0x00, 0x00, 0x00, 0x33, 0x00, 0x00, 0x80
    .byte 0x10, 0x00, 0x00, 0x00, 0x38, 0x40, 0x00, 0x00, 0x08, 0x00, 0x00, 0x00
    .byte 0x02, 0x00, 0x00, 0x00, 0x18, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x0b, 0x00, 0x00, 0x00, 0x50, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x0e, 0x00, 0x00, 0x00
    .byte 0x20, 0x00, 0x00, 0x00, 0x0c, 0x00, 0x00, 0x00, 0x2f, 0x75, 0x73, 0x72
    .byte 0x2f, 0x6c, 0x69, 0x62, 0x2f, 0x64, 0x79, 0x6c, 0x64, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x1b, 0x00, 0x00, 0x00, 0x18, 0x00, 0x00, 0x00
    .byte 0x10, 0x11, 0x12, 0x13, 0x14, 0x15, 0x16, 0x17, 0x18, 0x19, 0x1a, 0x1b
    .byte 0x1c, 0x1d, 0x1e, 0x1f, 0x32, 0x00, 0x00, 0x00, 0x20, 0x00, 0x00, 0x00
    .byte 0x01, 0x00, 0x00, 0x00, 0x00, 0x00, 0x0f, 0x00, 0x00, 0x00, 0x0f, 0x00
    .byte 0x01, 0x00, 0x00, 0x00, 0x03, 0x00, 0x00, 0x00, 0xe2, 0x69, 0x00, 0x00
    .byte 0x2a, 0x00, 0x00, 0x00, 0x10, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x28, 0x00, 0x00, 0x80, 0x18, 0x00, 0x00, 0x00
    .byte 0xb8, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x0c, 0x00, 0x00, 0x00, 0x38, 0x00, 0x00, 0x00
    .byte 0x18, 0x00, 0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00
    .byte 0x00, 0x00, 0x01, 0x00, 0x2f, 0x75, 0x73, 0x72, 0x2f, 0x6c, 0x69, 0x62
    .byte 0x2f, 0x6c, 0x69, 0x62, 0x53, 0x79, 0x73, 0x74, 0x65, 0x6d, 0x2e, 0x42
    .byte 0x2e, 0x64, 0x79, 0x6c, 0x69, 0x62, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x26, 0x00, 0x00, 0x00, 0x10, 0x00, 0x00, 0x00, 0x40, 0x40, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x29, 0x00, 0x00, 0x00, 0x10, 0x00, 0x00, 0x00
    .byte 0x40, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
meta_template:
    .byte 0x00, 0x00, 0x00, 0x00, 0x20, 0x00, 0x00, 0x00, 0x34, 0x00, 0x00, 0x00
    .byte 0x34, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x03, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00
