# Reference assembly listing (non-normative) for the macOS arm64 hex0 stage.
# The normative bootstrap input is hex0.hex; no step or test invokes an assembler on this file.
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
    mov x21, x0
    sub sp, sp, #0x2000
    mov x22, sp
    mov x23, #0x1000
    add x23, x22, x23
    mov x24, #0
    mov x25, #0
    mov x26, #-1
    mov x27, #0
    mov x28, #0
read_loop:
    mov x0, x20
    mov x1, x22
    mov x2, #0x1000
    mov x16, #3
    svc #0x80
    b.cs fail
    cbz x0, eof
    mov x24, x0
    mov x25, #0
next_byte:
    cmp x25, x24
    b.ge read_loop
    ldrb w9, [x22, x25]
    add x25, x25, #1
    cbz x27, not_comment
    cmp w9, #10
    b.ne next_byte
    mov x27, #0
    b next_byte
not_comment:
    cmp w9, #35
    b.ne check_space
    mov x27, #1
    b next_byte
check_space:
    cmp w9, #32
    b.le next_byte
    cmp w9, #48
    b.lo not_digit
    cmp w9, #57
    b.hi not_digit
    sub w10, w9, #48
    b have_nibble
not_digit:
    cmp w9, #97
    b.lo not_lower
    cmp w9, #102
    b.hi not_lower
    sub w10, w9, #87
    b have_nibble
not_lower:
    cmp w9, #65
    b.lo fail
    cmp w9, #70
    b.hi fail
    sub w10, w9, #55
have_nibble:
    cmp x26, #0
    b.ge second_nibble
    mov w26, w10
    b next_byte
second_nibble:
    lsl w11, w26, #4
    orr w11, w11, w10
    strb w11, [x23, x28]
    add x28, x28, #1
    mov x26, #-1
    cmp x28, #0x1000
    b.lt next_byte
    bl flush_out
    b next_byte
eof:
    cmp x26, #0
    b.ge fail
    bl flush_out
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
flush_out:
    cbz x28, flush_ret
    mov x12, x23
    mov x13, x28
flush_loop:
    cbz x13, flush_done
    mov x0, x21
    mov x1, x12
    mov x2, x13
    mov x16, #4
    svc #0x80
    b.cs fail
    cbz x0, fail
    add x12, x12, x0
    sub x13, x13, x0
    b flush_loop
flush_done:
    mov x28, #0
flush_ret:
    ret
