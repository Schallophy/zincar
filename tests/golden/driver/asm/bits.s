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

main:
    push rbp
    mov rbp, rsp
    sub rsp, 192
main_L0:
    mov rax, 240
    mov rcx, 60
    and rax, rcx
    mov [rbp-8], rax
    mov rax, [rbp-8]
    mov rcx, 48
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-16], rax
    mov rax, [rbp-16]
    test rax, rax
    jne main_L1
    jmp main_L2
main_L1:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
main_L2:
    mov rax, 1
    mov rcx, 10
    shl rax, cl
    mov [rbp-24], rax
    mov rax, [rbp-24]
    mov rcx, 1024
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-32], rax
    mov rax, [rbp-32]
    test rax, rax
    jne main_L3
    jmp main_L4
main_L3:
    mov rax, 2
    mov rsp, rbp
    pop rbp
    ret
main_L4:
    mov rax, 1024
    mov rcx, 5
    sar rax, cl
    mov [rbp-40], rax
    mov rax, [rbp-40]
    mov rcx, 32
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne main_L5
    jmp main_L6
main_L5:
    mov rax, 3
    mov rsp, rbp
    pop rbp
    ret
main_L6:
    mov rax, 0
    mov rcx, -1
    xor rax, rcx
    mov [rbp-56], rax
    mov rax, 0
    mov rcx, 1
    sub rax, rcx
    mov [rbp-64], rax
    mov rax, [rbp-56]
    mov rcx, [rbp-64]
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-72], rax
    mov rax, [rbp-72]
    test rax, rax
    jne main_L7
    jmp main_L8
main_L7:
    mov rax, 4
    mov rsp, rbp
    pop rbp
    ret
main_L8:
    mov rax, 5
    mov rcx, 3
    xor rax, rcx
    mov [rbp-80], rax
    mov rax, [rbp-80]
    mov rcx, 6
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-88], rax
    mov rax, [rbp-88]
    test rax, rax
    jne main_L9
    jmp main_L10
main_L9:
    mov rax, 5
    mov rsp, rbp
    pop rbp
    ret
main_L10:
    mov rax, 5
    mov rcx, 2
    or rax, rcx
    mov [rbp-96], rax
    mov rax, [rbp-96]
    mov rcx, 7
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-104], rax
    mov rax, [rbp-104]
    test rax, rax
    jne main_L11
    jmp main_L12
main_L11:
    mov rax, 6
    mov rsp, rbp
    pop rbp
    ret
main_L12:
    mov rax, 1
    mov rcx, 2
    add rax, rcx
    mov [rbp-112], rax
    mov rax, [rbp-112]
    mov rcx, 3
    shl rax, cl
    mov [rbp-120], rax
    mov rax, [rbp-120]
    mov rcx, 24
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-128], rax
    mov rax, [rbp-128]
    test rax, rax
    jne main_L13
    jmp main_L14
main_L13:
    mov rax, 7
    mov rsp, rbp
    pop rbp
    ret
main_L14:
    mov rax, 0
    mov rcx, 5
    sub rax, rcx
    mov [rbp-136], rax
    mov rax, [rbp-136]
    mov rcx, 2
    cqo
    idiv rcx
    mov [rbp-144], rax
    mov rax, 0
    mov rcx, 2
    sub rax, rcx
    mov [rbp-152], rax
    mov rax, [rbp-144]
    mov rcx, [rbp-152]
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-160], rax
    mov rax, [rbp-160]
    test rax, rax
    jne main_L15
    jmp main_L16
main_L15:
    mov rax, 8
    mov rsp, rbp
    pop rbp
    ret
main_L16:
    mov rax, 0
    mov rcx, 5
    sub rax, rcx
    mov [rbp-168], rax
    mov rax, [rbp-168]
    mov rcx, 2
    cqo
    idiv rcx
    mov rax, rdx
    mov [rbp-176], rax
    mov rax, 0
    mov rcx, 1
    sub rax, rcx
    mov [rbp-184], rax
    mov rax, [rbp-176]
    mov rcx, [rbp-184]
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-192], rax
    mov rax, [rbp-192]
    test rax, rax
    jne main_L17
    jmp main_L18
main_L17:
    mov rax, 9
    mov rsp, rbp
    pop rbp
    ret
main_L18:
    mov rax, 42
    mov rsp, rbp
    pop rbp
    ret
