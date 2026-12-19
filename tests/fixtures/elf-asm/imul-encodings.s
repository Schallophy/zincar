.text
_start:
    imul rax, rbx
    imul r8, r9
    imul rax, rbx, 127
    imul r9, r10, -128
    imul rax, r11, 128
    imul r12, rax, -129
    imul r15, r14, 2147483647
    imul rdx, r8, -2147483648
    imul rdi, rsi, +0x7f
    ret
