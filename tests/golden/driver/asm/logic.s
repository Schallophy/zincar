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

count:
    push rbp
    mov rbp, rsp
    sub rsp, 80
    mov [rbp-8], rdi
count_L0:
    mov rax, 0
    mov [rbp-16], rax
    mov rax, 0
    mov [rbp-24], rax
    jmp count_L1
count_L1:
    mov rax, [rbp-16]
    mov rcx, [rbp-8]
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-32], rax
    mov rax, [rbp-32]
    test rax, rax
    jne count_L2
    jmp count_L3
count_L2:
    mov rax, [rbp-16]
    mov rcx, 1
    add rax, rcx
    mov [rbp-16], rax
    mov rax, [rbp-16]
    mov rcx, 2
    cqo
    idiv rcx
    mov rax, rdx
    mov [rbp-40], rax
    mov rax, [rbp-40]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne count_L4
    jmp count_L5
count_L4:
    mov rax, 1
    mov [rbp-56], rax
    jmp count_L6
count_L5:
    mov rax, [rbp-16]
    mov rcx, 3
    cqo
    idiv rcx
    mov rax, rdx
    mov [rbp-64], rax
    mov rax, [rbp-64]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-72], rax
    mov rax, [rbp-72]
    mov rcx, 0
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-56], rax
count_L6:
    mov rax, [rbp-56]
    test rax, rax
    jne count_L7
    jmp count_L8
count_L7:
    mov rax, [rbp-24]
    mov rcx, 1
    add rax, rcx
    mov [rbp-24], rax
count_L8:
    mov rax, [rbp-16]
    mov rcx, 10
    cmp rax, rcx
    setg al
    movzx rax, al
    mov [rbp-80], rax
    mov rax, [rbp-80]
    test rax, rax
    jne count_L9
    jmp count_L10
count_L9:
    jmp count_L3
count_L10:
    jmp count_L1
count_L3:
    mov rax, [rbp-24]
    mov rsp, rbp
    pop rbp
    ret

sum_odd:
    push rbp
    mov rbp, rsp
    sub rsp, 48
    mov [rbp-8], rdi
sum_odd_L0:
    mov rax, 0
    mov [rbp-16], rax
    mov rax, 0
    mov [rbp-24], rax
    jmp sum_odd_L1
sum_odd_L1:
    mov rax, [rbp-16]
    mov rcx, [rbp-8]
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-32], rax
    mov rax, [rbp-32]
    test rax, rax
    jne sum_odd_L2
    jmp sum_odd_L3
sum_odd_L2:
    mov rax, [rbp-16]
    mov rcx, 1
    add rax, rcx
    mov [rbp-16], rax
    mov rax, [rbp-16]
    mov rcx, 2
    cqo
    idiv rcx
    mov rax, rdx
    mov [rbp-40], rax
    mov rax, [rbp-40]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne sum_odd_L4
    jmp sum_odd_L5
sum_odd_L4:
    jmp sum_odd_L1
sum_odd_L5:
    mov rax, [rbp-24]
    mov rcx, [rbp-16]
    add rax, rcx
    mov [rbp-24], rax
    jmp sum_odd_L1
sum_odd_L3:
    mov rax, [rbp-24]
    mov rsp, rbp
    pop rbp
    ret

sign:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    mov [rbp-8], rdi
sign_L0:
    mov rax, [rbp-8]
    mov rcx, 0
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-16], rax
    mov rax, [rbp-16]
    test rax, rax
    jne sign_L1
    jmp sign_L2
sign_L1:
    mov rax, 0
    mov rcx, 1
    sub rax, rcx
    mov [rbp-24], rax
    mov rax, [rbp-24]
    mov rsp, rbp
    pop rbp
    ret
sign_L2:
    mov rax, [rbp-8]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-32], rax
    mov rax, [rbp-32]
    test rax, rax
    jne sign_L4
    jmp sign_L5
sign_L4:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret
sign_L5:
sign_L3:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret

main:
    push rbp
    mov rbp, rsp
    sub rsp, 192
main_L0:
    mov rax, 20
    mov [rbp-8], rax
    mov rdi, [rbp-8]
    call count
    mov [rbp-16], rax
    mov rax, [rbp-16]
    mov rcx, 7
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-24], rax
    mov rax, [rbp-24]
    test rax, rax
    jne main_L1
    jmp main_L2
main_L1:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
main_L2:
    mov rax, 9
    mov [rbp-32], rax
    mov rdi, [rbp-32]
    call sum_odd
    mov [rbp-40], rax
    mov rax, [rbp-40]
    mov rcx, 25
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne main_L3
    jmp main_L4
main_L3:
    mov rax, 2
    mov rsp, rbp
    pop rbp
    ret
main_L4:
    mov rax, 0
    mov rcx, 5
    sub rax, rcx
    mov [rbp-56], rax
    mov rdi, [rbp-56]
    call sign
    mov [rbp-64], rax
    mov rax, 0
    mov rcx, 1
    sub rax, rcx
    mov [rbp-72], rax
    mov rax, [rbp-64]
    mov rcx, [rbp-72]
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-80], rax
    mov rax, [rbp-80]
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
    mov [rbp-88], rax
    mov rdi, [rbp-88]
    call sign
    mov [rbp-96], rax
    mov rax, [rbp-96]
    mov rcx, 0
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-104], rax
    mov rax, [rbp-104]
    test rax, rax
    jne main_L7
    jmp main_L8
main_L7:
    mov rax, 4
    mov rsp, rbp
    pop rbp
    ret
main_L8:
    mov rax, 42
    mov [rbp-112], rax
    mov rdi, [rbp-112]
    call sign
    mov [rbp-120], rax
    mov rax, [rbp-120]
    mov rcx, 1
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-128], rax
    mov rax, [rbp-128]
    test rax, rax
    jne main_L9
    jmp main_L10
main_L9:
    mov rax, 5
    mov rsp, rbp
    pop rbp
    ret
main_L10:
    mov rax, 0
    mov [rbp-136], rax
    mov rax, [rbp-136]
    test rax, rax
    jne main_L11
    jmp main_L12
main_L11:
    mov rax, 1
    mov [rbp-144], rax
    jmp main_L13
main_L12:
    mov rax, 1
    mov rcx, 0
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-144], rax
main_L13:
    mov rax, [rbp-144]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-152], rax
    mov rax, [rbp-152]
    test rax, rax
    jne main_L14
    jmp main_L15
main_L14:
    mov rax, 6
    mov rsp, rbp
    pop rbp
    ret
main_L15:
    mov rax, 1
    mov [rbp-160], rax
    mov rax, [rbp-160]
    test rax, rax
    jne main_L16
    jmp main_L17
main_L16:
    mov rax, 0
    mov rcx, 0
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-168], rax
    jmp main_L18
main_L17:
    mov rax, 0
    mov [rbp-168], rax
main_L18:
    mov rax, [rbp-168]
    test rax, rax
    jne main_L19
    jmp main_L20
main_L19:
    mov rax, 7
    mov rsp, rbp
    pop rbp
    ret
main_L20:
    mov rax, 2
    mov [rbp-176], rax
    mov rax, [rbp-176]
    test rax, rax
    jne main_L21
    jmp main_L22
main_L21:
    mov rax, 3
    mov rcx, 0
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-184], rax
    jmp main_L23
main_L22:
    mov rax, 0
    mov [rbp-184], rax
main_L23:
    mov rax, [rbp-184]
    mov rcx, 1
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-192], rax
    mov rax, [rbp-192]
    test rax, rax
    jne main_L24
    jmp main_L25
main_L24:
    mov rax, 8
    mov rsp, rbp
    pop rbp
    ret
main_L25:
    mov rax, 7
    mov rsp, rbp
    pop rbp
    ret
