// Auditable native hex decoder: source-sized allocations and ARM64 fixups.
// B<word>:label inserts imm26, C<word>:label imm19, A<word>:label ADR imm21.
// Each word is eight hexadecimal digits; the relocation field must be zero.
.text
.globl _start
_start:
    cmp x0, #3
    b.ne Lusage
    mov x23, x1
    ldr x0, [x23, #8]
    mov x1, #0
    mov x2, #0
    mov x16, #5
    svc #0x80
    b.cs Lfail
    mov x26, x0
    mov x0, x26
    mov x1, #0
    mov x2, #2
    mov x16, #199
    svc #0x80
    b.cs Lfail
    // Bound only by representability of source-derived table storage.
    mov x9, #24
    umulh x10, x0, x9
    cbnz x10, Lfail
    mul x10, x0, x9
    tbnz x10, #63, Lfail
    mov x24, x0
    mov x0, x26
    mov x1, #0
    mov x2, #0
    mov x16, #199
    svc #0x80
    b.cs Lfail
    cbnz x0, Lfail
    mov x0, x24
    bl Lalloc
    mov x19, x0
    add x21, x19, x24
    mov x20, x19
Lread:
    cmp x20, x21
    b.hs Lread_end
    mov x0, x26
    mov x1, x20
    sub x2, x21, x20
    mov x16, #3
    svc #0x80
    b.cc Lread_ok
    cmp x0, #4
    b.eq Lread
    b Lfail
Lread_ok:
    cbz x0, Lfail
    add x20, x20, x0
    cmp x20, x21
    b.hi Lfail
    b Lread
Lread_end:
    sub sp, sp, #16
Lread_probe:
    mov x0, x26
    mov x1, sp
    mov x2, #1
    mov x16, #3
    svc #0x80
    b.cc Leof
    cmp x0, #4
    b.eq Lread_probe
    b Lfail
Leof:
    add sp, sp, #16
    cbnz x0, Lfail
    mov x0, x26
    mov x16, #6
    svc #0x80
    b.cs Lfail
    // Every actual label consumes at least two bytes of source.
    // Reserve a source-sized upper bound; only used pages are touched.
    mov x9, #24
    mul x0, x24, x9
    bl Lalloc
    mov x27, x0
    mov x20, x19
    mov x24, #0
    mov x22, #0
Lp1:
    bl skip_ws
    cmp x20, x21
    b.hs Lp1_done
    ldrb w9, [x20]
    cmp w9, #58
    b.eq Llabel
    cmp w9, #64
    b.eq Lp1_abs
    bl Lreloc_kind
    cbnz w0, Lp1_rel
    bl parse_hex_byte
    add x22, x22, #1
    b Lp1
Llabel:
    add x20, x20, #1
    bl scan_name
    bl Llookup
    cmn x9, #1
    b.ne Lfail
    mov x9, #24
    madd x10, x24, x9, x27
    stp x11, x12, [x10]
    str x22, [x10, #16]
    add x24, x24, #1
    b Lp1
Lp1_abs:
    add x20, x20, #1
    bl scan_name
    adds x22, x22, #8
    b.cs Lfail
    b Lp1
Lp1_rel:
    bl Lparse_reloc
    adds x22, x22, #4
    b.cs Lfail
    b Lp1
Lp1_done:
    tbnz x22, #63, Lfail
    mov x25, x22
    mov x0, x25
    bl Lalloc
    mov x28, x0
    mov x20, x19
    mov x22, #0
Lp2:
    bl skip_ws
    cmp x20, x21
    b.hs Lp2_done
    ldrb w9, [x20]
    cmp w9, #58
    b.eq Lp2_label
    cmp w9, #64
    b.eq Lp2_abs
    bl Lreloc_kind
    cbnz w0, Lp2_rel
    bl parse_hex_byte
    strb w0, [x28, x22]
    add x22, x22, #1
    b Lp2
Lp2_label:
    add x20, x20, #1
    bl scan_name
    b Lp2
Lp2_abs:
    add x20, x20, #1
    bl scan_name
    bl Llookup
    cmn x9, #1
    b.eq Lfail
    mov x14, #0x100000000
    adds x14, x14, x9
    b.cs Lfail
    str x14, [x28, x22]
    add x22, x22, #8
    b Lp2
Lp2_rel:
    tst x22, #3
    b.ne Lfail
    bl Lparse_reloc
    stp x14, x15, [sp, #-16]!
    bl Llookup
    cmn x9, #1
    b.eq Lfail
    ldp x14, x15, [sp], #16
    // x10 = displacement from this instruction to the named byte.
    sub x10, x9, x22
    cmp w15, #65
    b.eq Lfix_adr
    tst x10, #3
    b.ne Lfail
    cmp w15, #66
    b.eq Lfix_b
    // Conditional/compare branch imm19 is a signed word displacement.
    mov x9, #0x100000
    add x9, x10, x9
    cmp x9, #0x200000
    b.hs Lfail
    ubfx w10, w10, #2, #19
    orr w14, w14, w10, lsl #5
    b Lfix_done
Lfix_b:
    mov x9, #0x8000000
    add x9, x10, x9
    mov x11, #0x10000000
    cmp x9, x11
    b.hs Lfail
    ubfx w10, w10, #2, #26
    orr w14, w14, w10
    b Lfix_done
Lfix_adr:
    mov x9, #0x100000
    add x9, x10, x9
    cmp x9, #0x200000
    b.hs Lfail
    ubfx w9, w10, #0, #2
    orr w14, w14, w9, lsl #29
    ubfx w10, w10, #2, #19
    orr w14, w14, w10, lsl #5
Lfix_done:
    str w14, [x28, x22]
    add x22, x22, #4
    b Lp2
Lp2_done:
    cmp x22, x25
    b.ne Lfail
    // Only publish output after all names, bytes and relocations validate.
    ldr x0, [x23, #16]
    mov x1, #0x601
    mov x2, #0x1ed
    mov x16, #5
    svc #0x80
    b.cs Lfail
    mov x23, x0
    mov x20, x28
    mov x21, x25
Lwrite:
    cbz x21, Lwrite_done
    mov x0, x23
    mov x1, x20
    mov x2, x21
    mov x16, #4
    svc #0x80
    b.cc Lwrite_ok
    cmp x0, #4
    b.eq Lwrite
    b Lfail
Lwrite_ok:
    cbz x0, Lfail
    cmp x0, x21
    b.hi Lfail
    add x20, x20, x0
    sub x21, x21, x0
    b Lwrite
Lwrite_done:
    mov x0, x23
    mov x16, #6
    svc #0x80
    b.cs Lfail
    mov x0, #0
    b Lexit
Lusage:
    mov x0, #2
    b Lexit
Lfail:
    mov x0, #1
Lexit:
    mov x16, #1
    svc #0x80

Lalloc:
    mov x1, x0
    cbnz x1, Lalloc_size
    mov x1, #1
Lalloc_size:
    mov x0, #0
    mov x2, #3
    mov x3, #0x1002
    mov x4, #-1
    mov x5, #0
    mov x16, #197
    svc #0x80
    b.cs Lfail
    ret

// Detect only a complete relocation prefix, not an ordinary hex byte.
Lreloc_kind:
    mov w0, #0
    add x9, x20, #10
    cmp x9, x21
    b.hi Lkind_done
    ldrb w9, [x20, #9]
    cmp w9, #58
    b.ne Lkind_done
    ldrb w9, [x20]
    cmp w9, #65
    b.lo Lkind_done
    cmp w9, #67
    b.hi Lkind_done
    mov w0, w9
Lkind_done:
    ret
Lparse_reloc:
    stp x29, x30, [sp, #-16]!
    mov w15, w0
    mov w14, #0
    add x20, x20, #1
    mov x17, #4
Lparse_word:
    bl parse_hex_byte
    lsl w14, w14, #8
    orr w14, w14, w0
    subs x17, x17, #1
    b.ne Lparse_word
    ldrb w9, [x20], #1
    cmp w9, #58
    b.ne Lfail
    bl scan_name
    // Reject incorrect instruction form or nonzero relocation field.
    cmp w15, #65
    b.eq Lvalidate_adr
    cmp w15, #66
    b.eq Lvalidate_b
    tst w14, #0x00ffffe0
    b.ne Lfail
    and w9, w14, #0x7e000000
    mov w10, #0x34000000
    cmp w9, w10
    b.eq Lreloc_ok
    and w9, w14, #0xff000000
    mov w10, #0x54000000
    cmp w9, w10
    b.ne Lfail
    tbnz w14, #4, Lfail
    b Lreloc_ok
Lvalidate_adr:
    and w9, w14, #0xffffffe0
    mov w10, #0x10000000
    cmp w9, w10
    b.ne Lfail
    b Lreloc_ok
Lvalidate_b:
    mov w9, #0x14000000
    cmp w14, w9
    b.eq Lreloc_ok
    mov w9, #0x94000000
    cmp w14, w9
    b.ne Lfail
Lreloc_ok:
    ldp x29, x30, [sp], #16
    ret

Llookup:
    mov x13, #0
Llookup_next:
    cmp x13, x24
    b.hs Llookup_missing
    mov x9, #24
    madd x10, x13, x9, x27
    ldp x9, x14, [x10]
    cmp x14, x12
    b.ne Llookup_skip
    mov x14, #0
Llookup_byte:
    cmp x14, x12
    b.hs Llookup_found
    ldrb w15, [x9, x14]
    ldrb w16, [x11, x14]
    cmp w15, w16
    b.ne Llookup_skip
    add x14, x14, #1
    b Llookup_byte
Llookup_found:
    ldr x9, [x10, #16]
    ret
Llookup_skip:
    add x13, x13, #1
    b Llookup_next
Llookup_missing:
    mov x9, #-1
    ret
skip_ws:
sw_loop:
    cmp x20, x21
    b.hs sw_ret
    ldrb w9, [x20]
    cmp w9, #32
    b.ls sw_adv
    cmp w9, #35
    b.ne sw_ret
    add x20, x20, #1
sw_comment:
    cmp x20, x21
    b.hs sw_ret
    ldrb w9, [x20]
    cmp w9, #10
    b.eq sw_comment_end
    add x20, x20, #1
    b sw_comment
sw_comment_end:
    add x20, x20, #1
    b sw_loop
sw_adv:
    add x20, x20, #1
    b sw_loop
sw_ret:
    ret
scan_name:
    mov x11, x20
sn_loop:
    cmp x20, x21
    b.hs sn_done
    ldrb w9, [x20]
    cmp w9, #32
    b.ls sn_done
    cmp w9, #35
    b.eq sn_done
    add x20, x20, #1
    b sn_loop
sn_done:
    sub x12, x20, x11
    cbz x12, Lfail
    ret
parse_hex_byte:
    add x9, x20, #2
    cmp x9, x21
    b.hi Lfail
    ldrb w10, [x20]
    cmp w10, #48
    b.lo pn_lower
    cmp w10, #57
    b.hi pn_lower
    sub w12, w10, #48
    b pn_second
pn_lower:
    cmp w10, #97
    b.lo pn_upper
    cmp w10, #102
    b.hi pn_upper
    sub w12, w10, #87
    b pn_second
pn_upper:
    cmp w10, #65
    b.lo Lfail
    cmp w10, #70
    b.hi Lfail
    sub w12, w10, #55
pn_second:
    ldrb w10, [x20, #1]
    cmp w10, #48
    b.lo pn2_lower
    cmp w10, #57
    b.hi pn2_lower
    sub w9, w10, #48
    b pn_done
pn2_lower:
    cmp w10, #97
    b.lo pn2_upper
    cmp w10, #102
    b.hi pn2_upper
    sub w9, w10, #87
    b pn_done
pn2_upper:
    cmp w10, #65
    b.lo Lfail
    cmp w10, #70
    b.hi Lfail
    sub w9, w10, #55
pn_done:
    lsl w12, w12, #4
    orr w0, w12, w9
    add x20, x20, #2
    ret
