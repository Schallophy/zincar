.intel_syntax noprefix
.text
.globl _start
_start:
    mov r10, 84
    cvtsi2sd xmm10, r10
    mov r11, 2
    cvtsi2sd xmm11, r11
    divsd xmm10, xmm11
    movq r14, xmm10
    movq xmm13, r14
    addsd xmm13, xmm11
    subsd xmm13, xmm11
    mulsd xmm11, xmm13
    ucomisd xmm13, xmm10
    sete al
    setnp cl
    and al, cl
    movzx rdx, al
    ucomisd xmm11, xmm10
    setp al
    movzx rcx, al
    cvttsd2si rdi, xmm13
    sub rdi, rdx
    add rdi, rcx
    mov rax, 60
    syscall
