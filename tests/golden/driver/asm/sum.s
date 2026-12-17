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

sum:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    mov [rbp-8], rdi
sum_L0:
    mov rax, 0
    mov [rbp-16], rax
    mov rax, 0
    mov [rbp-24], rax
    jmp sum_L1
sum_L1:
    mov rax, [rbp-24]
    mov rcx, [rbp-8]
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-32], rax
    mov rax, [rbp-32]
    test rax, rax
    jne sum_L2
    jmp sum_L3
sum_L2:
    mov rax, [rbp-16]
    mov rcx, [rbp-24]
    add rax, rcx
    mov [rbp-16], rax
    mov rax, [rbp-24]
    mov rcx, 1
    add rax, rcx
    mov [rbp-24], rax
    jmp sum_L1
sum_L3:
    mov rax, [rbp-16]
    mov rsp, rbp
    pop rbp
    ret

main:
    push rbp
    mov rbp, rsp
    sub rsp, 16
    mov rax, 10
    mov [rbp-8], rax
    mov rdi, [rbp-8]
    call sum
    mov [rbp-16], rax
    mov rax, [rbp-16]
    mov rsp, rbp
    pop rbp
    ret
