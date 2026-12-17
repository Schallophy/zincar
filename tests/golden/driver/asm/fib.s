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

fib:
    push rbp
    mov rbp, rsp
    sub rsp, 64
    mov [rbp-8], rdi
fib_L0:
    mov rax, [rbp-8]
    mov rcx, 2
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-16], rax
    mov rax, [rbp-16]
    test rax, rax
    jne fib_L1
    jmp fib_L2
fib_L1:
    mov rax, [rbp-8]
    mov rsp, rbp
    pop rbp
    ret
fib_L2:
    mov rax, [rbp-8]
    mov rcx, 1
    sub rax, rcx
    mov [rbp-24], rax
    mov rdi, [rbp-24]
    call fib
    mov [rbp-32], rax
    mov rax, [rbp-8]
    mov rcx, 2
    sub rax, rcx
    mov [rbp-40], rax
    mov rdi, [rbp-40]
    call fib
    mov [rbp-48], rax
    mov rax, [rbp-32]
    mov rcx, [rbp-48]
    add rax, rcx
    mov [rbp-56], rax
    mov rax, [rbp-56]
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
    call fib
    mov [rbp-16], rax
    mov rax, [rbp-16]
    mov rsp, rbp
    pop rbp
    ret
