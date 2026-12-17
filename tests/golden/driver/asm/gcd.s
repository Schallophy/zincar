.intel_syntax noprefix
.text
.globl _start
_start:
    mov r12, rsp
    mov eax, 9
    xor edi, edi
    mov esi, 33554432
    mov edx, 3
    mov r10d, 0x22
    mov r8, -1
    xor r9d, r9d
    syscall
    add rax, 33554432
    lea rsp, [rax-16]
    call main
    mov rdi, rax
    mov eax, 60
    syscall

gcd:
    push rbp
    mov rbp, rsp
    sub rsp, 48
    mov [rbp-8], rdi
    mov [rbp-16], rsi
gcd_L0:
    mov rax, [rbp-16]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-24], rax
    mov rax, [rbp-24]
    test rax, rax
    jne gcd_L1
    jmp gcd_L2
gcd_L1:
    mov rax, [rbp-8]
    mov rsp, rbp
    pop rbp
    ret
gcd_L2:
    mov rax, [rbp-8]
    mov rcx, [rbp-16]
    cqo
    idiv rcx
    mov rax, rdx
    mov [rbp-32], rax
    mov rdi, [rbp-16]
    mov rsi, [rbp-32]
    call gcd
    mov [rbp-40], rax
    mov rax, [rbp-40]
    mov rsp, rbp
    pop rbp
    ret

main:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    mov rax, 1071
    mov [rbp-8], rax
    mov rax, 462
    mov [rbp-16], rax
    mov rdi, [rbp-8]
    mov rsi, [rbp-16]
    call gcd
    mov [rbp-24], rax
    mov rax, [rbp-24]
    mov rsp, rbp
    pop rbp
    ret
