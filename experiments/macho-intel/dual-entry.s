.intel_syntax noprefix
.text
.globl _start
.globl _zincar_dyld_start
_start:
    mov r12, rsp
    jmp L_body

_zincar_dyld_start:
    sub rsp, 2048
    mov r12, rsp
    cmp rdi, 64
    jg L_failure
    cmp rdi, 0
    jl L_failure
    mov [r12], rdi
    lea r13, [r12 + 8]
    mov rcx, rdi
L_argv:
    test rcx, rcx
    je L_argv_done
    mov rax, [rsi]
    mov [r13], rax
    add r13, 8
    add rsi, 8
    sub rcx, 1
    jmp L_argv
L_argv_done:
    xor eax, eax
    mov [r13], rax
    add r13, 8
    mov rcx, 128
L_env:
    test rcx, rcx
    je L_failure
    mov rax, [rdx]
    mov [r13], rax
    test rax, rax
    je L_body
    add r13, 8
    add rdx, 8
    sub rcx, 1
    jmp L_env

L_body:
    mov rax, [r12]
    cmp rax, 2
    jne L_bad_argc
    mov rax, [r12 + 16]
    mov al, [rax]
    and rax, 255
    cmp rax, 65
    jne L_bad_arg
    lea r13, [r12 + 32]
    mov rcx, 128
L_check_env:
    test rcx, rcx
    je L_bad_env
    mov rbx, [r13]
    test rbx, rbx
    je L_bad_env
    mov al, [rbx]
    and rax, 255
    cmp rax, 90
    jne L_next_env
    mov al, [rbx + 1]
    and rax, 255
    cmp rax, 73
    je L_success
L_next_env:
    add r13, 8
    sub rcx, 1
    jmp L_check_env
L_success:
    mov eax, 0x2000004
    mov edi, 1
    lea rsi, [rip + L_msg]
    mov edx, 4
    syscall
    mov edi, 42
    jmp L_exit
L_bad_argc:
    mov edi, 9
    jmp L_exit
L_bad_arg:
    mov edi, 10
    jmp L_exit
L_bad_env:
    mov edi, 11
    jmp L_exit
L_failure:
    mov edi, 1
L_exit:
    mov eax, 0x2000001
    syscall
.data
L_msg:
    .ascii "ABI\n"
