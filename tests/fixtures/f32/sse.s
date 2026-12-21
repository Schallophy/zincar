.intel_syntax noprefix
.text
.globl _start
_start:
    mov r10, 84
    cvtsi2ss xmm10, r10
    mov r11, 2
    cvtsi2ss xmm11, r11
    divss xmm10, xmm11
    movd eax, xmm10
    movd xmm9, eax
    addss xmm9, xmm11
    subss xmm9, xmm11
    mulss xmm11, xmm9
    ucomiss xmm9, xmm10
    sete al
    setnp cl
    and al, cl
    movzx rdx, al
    ucomiss xmm11, xmm10
    setp al
    movzx rcx, al
    cvtss2sd xmm12, xmm10
    cvtsd2ss xmm13, xmm12
    cvttss2si rdi, xmm9
    sub rdi, rdx
    add rdi, rcx
    mov rax, 60
    syscall
