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

zcr_strlen:
    push rbp
    mov rbp, rsp
    sub rsp, 48
    mov [rbp-8], rdi
zcr_strlen_L0:
    mov rax, [rbp-8]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-16], rax
    mov rax, [rbp-16]
    test rax, rax
    jne zcr_strlen_L1
    jmp zcr_strlen_L2
zcr_strlen_L1:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret
zcr_strlen_L2:
    mov rax, 0
    mov [rbp-24], rax
    jmp zcr_strlen_L3
zcr_strlen_L3:
    mov rax, [rbp-8]
    mov rcx, [rbp-24]
    add rax, rcx
    mov [rbp-32], rax
    mov rax, [rbp-32]
    movzx rax, byte ptr [rax]
    mov [rbp-40], rax
    mov rax, [rbp-40]
    mov rcx, 0
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne zcr_strlen_L4
    jmp zcr_strlen_L5
zcr_strlen_L4:
    mov rax, [rbp-24]
    mov rcx, 1
    add rax, rcx
    mov [rbp-24], rax
    jmp zcr_strlen_L3
zcr_strlen_L5:
    mov rax, [rbp-24]
    mov rsp, rbp
    pop rbp
    ret

zcr_write_n:
    push rbp
    mov rbp, rsp
    sub rsp, 80
    mov [rbp-8], rdi
    mov [rbp-16], rsi
    mov [rbp-24], rdx
zcr_write_n_L0:
    mov rax, 0
    mov [rbp-32], rax
    jmp zcr_write_n_L1
zcr_write_n_L1:
    mov rax, [rbp-32]
    mov rcx, [rbp-24]
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-40], rax
    mov rax, [rbp-40]
    test rax, rax
    jne zcr_write_n_L2
    jmp zcr_write_n_L3
zcr_write_n_L2:
    mov rax, [rbp-16]
    mov rcx, [rbp-32]
    add rax, rcx
    mov [rbp-48], rax
    mov rax, [rbp-24]
    mov rcx, [rbp-32]
    sub rax, rcx
    mov [rbp-56], rax
    mov rdi, [rbp-8]
    mov rsi, [rbp-48]
    mov rdx, [rbp-56]
    mov rax, 1
    syscall
    mov [rbp-64], rax
    mov rax, [rbp-64]
    mov rcx, 0
    cmp rax, rcx
    setle al
    movzx rax, al
    mov [rbp-72], rax
    mov rax, [rbp-72]
    test rax, rax
    jne zcr_write_n_L4
    jmp zcr_write_n_L5
zcr_write_n_L4:
    mov rax, [rbp-32]
    mov rsp, rbp
    pop rbp
    ret
zcr_write_n_L5:
    mov rax, [rbp-32]
    mov rcx, [rbp-64]
    add rax, rcx
    mov [rbp-32], rax
    jmp zcr_write_n_L1
zcr_write_n_L3:
    mov rax, [rbp-32]
    mov rsp, rbp
    pop rbp
    ret

zcr_print:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    mov [rbp-8], rdi
    mov rax, 1
    mov [rbp-16], rax
    mov rdi, [rbp-8]
    call zcr_strlen
    mov [rbp-24], rax
    mov rdi, [rbp-16]
    mov rsi, [rbp-8]
    mov rdx, [rbp-24]
    call zcr_write_n
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_eprint:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    mov [rbp-8], rdi
    mov rax, 2
    mov [rbp-16], rax
    mov rdi, [rbp-8]
    call zcr_strlen
    mov [rbp-24], rax
    mov rdi, [rbp-16]
    mov rsi, [rbp-8]
    mov rdx, [rbp-24]
    call zcr_write_n
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_eprintln:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    mov [rbp-8], rdi
    mov rdi, [rbp-8]
    call zcr_eprint
    mov rax, 2
    mov [rbp-16], rax
    movabs rax, OFFSET .str0
    mov [rbp-24], rax
    mov rax, 1
    mov [rbp-32], rax
    mov rdi, [rbp-16]
    mov rsi, [rbp-24]
    mov rdx, [rbp-32]
    call zcr_write_n
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_putn_fd:
    push rbp
    mov rbp, rsp
    sub rsp, 176
    mov [rbp-8], rdi
    mov [rbp-16], rsi
zcr_putn_fd_L0:
    lea rax, [rbp-168]
    mov [rbp-24], rax
    mov rax, 32
    mov [rbp-32], rax
    mov rax, 0
    mov [rbp-40], rax
    mov rax, [rbp-16]
    mov rcx, 0
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne zcr_putn_fd_L1
    jmp zcr_putn_fd_L2
zcr_putn_fd_L1:
    mov rax, 1
    mov [rbp-40], rax
zcr_putn_fd_L2:
    mov rax, [rbp-16]
    mov [rbp-56], rax
    jmp zcr_putn_fd_L3
zcr_putn_fd_L3:
    mov rax, [rbp-56]
    mov rcx, 0
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-64], rax
    mov rax, [rbp-64]
    test rax, rax
    jne zcr_putn_fd_L4
    jmp zcr_putn_fd_L5
zcr_putn_fd_L4:
    mov rax, [rbp-56]
    mov rcx, 10
    cqo
    idiv rcx
    mov rax, rdx
    mov [rbp-72], rax
    mov rax, [rbp-72]
    mov rcx, 0
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-80], rax
    mov rax, [rbp-80]
    test rax, rax
    jne zcr_putn_fd_L6
    jmp zcr_putn_fd_L7
zcr_putn_fd_L6:
    mov rax, 0
    mov rcx, [rbp-72]
    sub rax, rcx
    mov [rbp-72], rax
zcr_putn_fd_L7:
    mov rax, [rbp-32]
    mov rcx, 1
    sub rax, rcx
    mov [rbp-32], rax
    mov rax, [rbp-24]
    mov rcx, [rbp-32]
    add rax, rcx
    mov [rbp-88], rax
    mov rax, 48
    mov rcx, [rbp-72]
    add rax, rcx
    mov [rbp-96], rax
    mov rax, [rbp-88]
    mov rcx, [rbp-96]
    mov [rax], cl
    mov rax, [rbp-56]
    mov rcx, 10
    cqo
    idiv rcx
    mov [rbp-56], rax
    jmp zcr_putn_fd_L3
zcr_putn_fd_L5:
    mov rax, [rbp-32]
    mov rcx, 32
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-104], rax
    mov rax, [rbp-104]
    test rax, rax
    jne zcr_putn_fd_L8
    jmp zcr_putn_fd_L9
zcr_putn_fd_L8:
    mov rax, [rbp-32]
    mov rcx, 1
    sub rax, rcx
    mov [rbp-32], rax
    mov rax, [rbp-24]
    mov rcx, [rbp-32]
    add rax, rcx
    mov [rbp-112], rax
    mov rax, [rbp-112]
    mov rcx, 48
    mov [rax], cl
zcr_putn_fd_L9:
    mov rax, [rbp-40]
    test rax, rax
    jne zcr_putn_fd_L10
    jmp zcr_putn_fd_L11
zcr_putn_fd_L10:
    mov rax, [rbp-32]
    mov rcx, 1
    sub rax, rcx
    mov [rbp-32], rax
    mov rax, [rbp-24]
    mov rcx, [rbp-32]
    add rax, rcx
    mov [rbp-120], rax
    mov rax, [rbp-120]
    mov rcx, 45
    mov [rax], cl
zcr_putn_fd_L11:
    mov rax, [rbp-24]
    mov rcx, [rbp-32]
    add rax, rcx
    mov [rbp-128], rax
    mov rax, 32
    mov rcx, [rbp-32]
    sub rax, rcx
    mov [rbp-136], rax
    mov rdi, [rbp-8]
    mov rsi, [rbp-128]
    mov rdx, [rbp-136]
    call zcr_write_n
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_putn:
    push rbp
    mov rbp, rsp
    sub rsp, 16
    mov [rbp-8], rdi
    mov rax, 1
    mov [rbp-16], rax
    mov rdi, [rbp-16]
    mov rsi, [rbp-8]
    call zcr_putn_fd
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_eputn:
    push rbp
    mov rbp, rsp
    sub rsp, 16
    mov [rbp-8], rdi
    mov rax, 2
    mov [rbp-16], rax
    mov rdi, [rbp-16]
    mov rsi, [rbp-8]
    call zcr_putn_fd
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_putc:
    push rbp
    mov rbp, rsp
    sub rsp, 48
    mov [rbp-8], rdi
    lea rax, [rbp-48]
    mov [rbp-16], rax
    mov rax, [rbp-16]
    mov rcx, [rbp-8]
    mov [rax], cl
    mov rax, 1
    mov [rbp-24], rax
    mov rax, 1
    mov [rbp-32], rax
    mov rdi, [rbp-24]
    mov rsi, [rbp-16]
    mov rdx, [rbp-32]
    call zcr_write_n
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_strncmp:
    push rbp
    mov rbp, rsp
    sub rsp, 96
    mov [rbp-8], rdi
    mov [rbp-16], rsi
    mov [rbp-24], rdx
zcr_strncmp_L0:
    mov rax, 0
    mov [rbp-32], rax
    jmp zcr_strncmp_L1
zcr_strncmp_L1:
    mov rax, [rbp-32]
    mov rcx, [rbp-24]
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-40], rax
    mov rax, [rbp-40]
    test rax, rax
    jne zcr_strncmp_L2
    jmp zcr_strncmp_L3
zcr_strncmp_L2:
    mov rax, [rbp-8]
    mov rcx, [rbp-32]
    add rax, rcx
    mov [rbp-48], rax
    mov rax, [rbp-48]
    movzx rax, byte ptr [rax]
    mov [rbp-56], rax
    mov rax, [rbp-16]
    mov rcx, [rbp-32]
    add rax, rcx
    mov [rbp-64], rax
    mov rax, [rbp-64]
    movzx rax, byte ptr [rax]
    mov [rbp-72], rax
    mov rax, [rbp-56]
    mov rcx, [rbp-72]
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-80], rax
    mov rax, [rbp-80]
    test rax, rax
    jne zcr_strncmp_L4
    jmp zcr_strncmp_L5
zcr_strncmp_L4:
    mov rax, [rbp-56]
    mov rcx, [rbp-72]
    sub rax, rcx
    mov [rbp-88], rax
    mov rax, [rbp-88]
    mov rsp, rbp
    pop rbp
    ret
zcr_strncmp_L5:
    mov rax, [rbp-32]
    mov rcx, 1
    add rax, rcx
    mov [rbp-32], rax
    jmp zcr_strncmp_L1
zcr_strncmp_L3:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_memcpy:
    push rbp
    mov rbp, rsp
    sub rsp, 64
    mov [rbp-8], rdi
    mov [rbp-16], rsi
    mov [rbp-24], rdx
zcr_memcpy_L0:
    mov rax, 0
    mov [rbp-32], rax
    jmp zcr_memcpy_L1
zcr_memcpy_L1:
    mov rax, [rbp-32]
    mov rcx, [rbp-24]
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-40], rax
    mov rax, [rbp-40]
    test rax, rax
    jne zcr_memcpy_L2
    jmp zcr_memcpy_L3
zcr_memcpy_L2:
    mov rax, [rbp-8]
    mov rcx, [rbp-32]
    add rax, rcx
    mov [rbp-48], rax
    mov rax, [rbp-16]
    mov rcx, [rbp-32]
    add rax, rcx
    mov [rbp-56], rax
    mov rax, [rbp-56]
    movzx rax, byte ptr [rax]
    mov [rbp-64], rax
    mov rax, [rbp-48]
    mov rcx, [rbp-64]
    mov [rax], cl
    mov rax, [rbp-32]
    mov rcx, 1
    add rax, rcx
    mov [rbp-32], rax
    jmp zcr_memcpy_L1
zcr_memcpy_L3:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_memset:
    push rbp
    mov rbp, rsp
    sub rsp, 48
    mov [rbp-8], rdi
    mov [rbp-16], rsi
    mov [rbp-24], rdx
zcr_memset_L0:
    mov rax, 0
    mov [rbp-32], rax
    jmp zcr_memset_L1
zcr_memset_L1:
    mov rax, [rbp-32]
    mov rcx, [rbp-24]
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-40], rax
    mov rax, [rbp-40]
    test rax, rax
    jne zcr_memset_L2
    jmp zcr_memset_L3
zcr_memset_L2:
    mov rax, [rbp-8]
    mov rcx, [rbp-32]
    add rax, rcx
    mov [rbp-48], rax
    mov rax, [rbp-48]
    mov rcx, [rbp-16]
    mov [rax], cl
    mov rax, [rbp-32]
    mov rcx, 1
    add rax, rcx
    mov [rbp-32], rax
    jmp zcr_memset_L1
zcr_memset_L3:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_strcmp:
    push rbp
    mov rbp, rsp
    sub rsp, 96
    mov [rbp-8], rdi
    mov [rbp-16], rsi
zcr_strcmp_L0:
    mov rax, 0
    mov [rbp-24], rax
    jmp zcr_strcmp_L1
zcr_strcmp_L1:
    mov rax, 1
    mov [rbp-32], rax
    mov rax, [rbp-32]
    test rax, rax
    jne zcr_strcmp_L2
    jmp zcr_strcmp_L3
zcr_strcmp_L2:
    mov rax, [rbp-8]
    mov rcx, [rbp-24]
    add rax, rcx
    mov [rbp-40], rax
    mov rax, [rbp-40]
    movzx rax, byte ptr [rax]
    mov [rbp-48], rax
    mov rax, [rbp-16]
    mov rcx, [rbp-24]
    add rax, rcx
    mov [rbp-56], rax
    mov rax, [rbp-56]
    movzx rax, byte ptr [rax]
    mov [rbp-64], rax
    mov rax, [rbp-48]
    mov rcx, [rbp-64]
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-72], rax
    mov rax, [rbp-72]
    test rax, rax
    jne zcr_strcmp_L4
    jmp zcr_strcmp_L5
zcr_strcmp_L4:
    mov rax, [rbp-48]
    mov rcx, [rbp-64]
    sub rax, rcx
    mov [rbp-80], rax
    mov rax, [rbp-80]
    mov rsp, rbp
    pop rbp
    ret
zcr_strcmp_L5:
    mov rax, [rbp-48]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-88], rax
    mov rax, [rbp-88]
    test rax, rax
    jne zcr_strcmp_L6
    jmp zcr_strcmp_L7
zcr_strcmp_L6:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret
zcr_strcmp_L7:
    mov rax, [rbp-24]
    mov rcx, 1
    add rax, rcx
    mov [rbp-24], rax
    jmp zcr_strcmp_L1
zcr_strcmp_L3:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_readfile:
    push rbp
    mov rbp, rsp
    sub rsp, 176
    mov [rbp-8], rdi
    mov [rbp-16], rsi
    mov [rbp-24], rdx
zcr_readfile_L0:
    mov rax, 0
    mov [rbp-32], rax
    mov rdi, [rbp-8]
    mov rsi, [rbp-32]
    mov rax, 2
    syscall
    mov [rbp-40], rax
    mov rax, [rbp-40]
    mov rcx, 0
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne zcr_readfile_L1
    jmp zcr_readfile_L2
zcr_readfile_L1:
    mov rax, [rbp-40]
    mov rsp, rbp
    pop rbp
    ret
zcr_readfile_L2:
    mov rax, 0
    mov [rbp-56], rax
    jmp zcr_readfile_L3
zcr_readfile_L3:
    mov rax, [rbp-56]
    mov rcx, [rbp-24]
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-64], rax
    mov rax, [rbp-64]
    test rax, rax
    jne zcr_readfile_L4
    jmp zcr_readfile_L5
zcr_readfile_L4:
    mov rax, [rbp-16]
    mov rcx, [rbp-56]
    add rax, rcx
    mov [rbp-72], rax
    mov rax, [rbp-24]
    mov rcx, [rbp-56]
    sub rax, rcx
    mov [rbp-80], rax
    mov rdi, [rbp-40]
    mov rsi, [rbp-72]
    mov rdx, [rbp-80]
    mov rax, 0
    syscall
    mov [rbp-88], rax
    mov rax, [rbp-88]
    mov rcx, 0
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-96], rax
    mov rax, [rbp-96]
    test rax, rax
    jne zcr_readfile_L6
    jmp zcr_readfile_L7
zcr_readfile_L6:
    mov rdi, [rbp-40]
    mov rax, 3
    syscall
    mov [rbp-104], rax
    mov rax, [rbp-88]
    mov rsp, rbp
    pop rbp
    ret
zcr_readfile_L7:
    mov rax, [rbp-88]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-112], rax
    mov rax, [rbp-112]
    test rax, rax
    jne zcr_readfile_L8
    jmp zcr_readfile_L9
zcr_readfile_L8:
    mov rdi, [rbp-40]
    mov rax, 3
    syscall
    mov [rbp-120], rax
    mov rax, [rbp-56]
    mov rsp, rbp
    pop rbp
    ret
zcr_readfile_L9:
    mov rax, [rbp-56]
    mov rcx, [rbp-88]
    add rax, rcx
    mov [rbp-56], rax
    jmp zcr_readfile_L3
zcr_readfile_L5:
    mov rax, [rbp-16]
    mov rcx, [rbp-24]
    add rax, rcx
    mov [rbp-128], rax
    mov rax, 1
    mov [rbp-136], rax
    mov rdi, [rbp-40]
    mov rsi, [rbp-128]
    mov rdx, [rbp-136]
    mov rax, 0
    syscall
    mov [rbp-144], rax
    mov rdi, [rbp-40]
    mov rax, 3
    syscall
    mov [rbp-152], rax
    mov rax, [rbp-144]
    mov rcx, 0
    cmp rax, rcx
    setg al
    movzx rax, al
    mov [rbp-160], rax
    mov rax, [rbp-160]
    test rax, rax
    jne zcr_readfile_L10
    jmp zcr_readfile_L11
zcr_readfile_L10:
    mov rax, [rbp-24]
    mov rcx, 1
    add rax, rcx
    mov [rbp-168], rax
    mov rax, [rbp-168]
    mov rsp, rbp
    pop rbp
    ret
zcr_readfile_L11:
    mov rax, [rbp-56]
    mov rsp, rbp
    pop rbp
    ret

zcr_exit:
    push rbp
    mov rbp, rsp
    sub rsp, 16
    mov [rbp-8], rdi
    mov rdi, [rbp-8]
    mov rax, 60
    syscall
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_argc:
    push rbp
    mov rbp, rsp
    sub rsp, 16
    mov [rbp-8], rdi
    mov rax, [rbp-8]
    mov rax, [rax]
    mov [rbp-16], rax
    mov rax, [rbp-16]
    mov rsp, rbp
    pop rbp
    ret

zcr_argv:
    push rbp
    mov rbp, rsp
    sub rsp, 48
    mov [rbp-8], rdi
    mov [rbp-16], rsi
    mov rax, [rbp-8]
    mov rcx, 8
    add rax, rcx
    mov [rbp-24], rax
    mov rax, [rbp-16]
    mov rcx, 8
    imul rax, rcx
    mov [rbp-32], rax
    mov rax, [rbp-24]
    mov rcx, [rbp-32]
    add rax, rcx
    mov [rbp-40], rax
    mov rax, [rbp-40]
    mov rax, [rax]
    mov [rbp-48], rax
    mov rax, [rbp-48]
    mov rsp, rbp
    pop rbp
    ret

zcr_str_concat:
    push rbp
    mov rbp, rsp
    sub rsp, 112
    mov [rbp-8], rdi
    mov [rbp-16], rsi
    mov [rbp-24], rdx
    mov [rbp-32], rcx
zcr_str_concat_L0:
    mov rdi, [rbp-24]
    call zcr_strlen
    mov [rbp-40], rax
    mov rdi, [rbp-32]
    call zcr_strlen
    mov [rbp-48], rax
    mov rax, [rbp-40]
    mov rcx, [rbp-48]
    add rax, rcx
    mov [rbp-56], rax
    mov rax, [rbp-56]
    mov rcx, 1
    add rax, rcx
    mov [rbp-64], rax
    mov rax, [rbp-64]
    mov rcx, [rbp-16]
    cmp rax, rcx
    setg al
    movzx rax, al
    mov [rbp-72], rax
    mov rax, [rbp-72]
    test rax, rax
    jne zcr_str_concat_L1
    jmp zcr_str_concat_L2
zcr_str_concat_L1:
    movabs rax, OFFSET .str1
    mov [rbp-80], rax
    mov rdi, [rbp-80]
    call zcr_eprint
    mov rax, 1
    mov [rbp-88], rax
    mov rdi, [rbp-88]
    call zcr_exit
zcr_str_concat_L2:
    mov rdi, [rbp-8]
    mov rsi, [rbp-24]
    mov rdx, [rbp-40]
    call zcr_memcpy
    mov rax, [rbp-8]
    mov rcx, [rbp-40]
    add rax, rcx
    mov [rbp-96], rax
    mov rdi, [rbp-96]
    mov rsi, [rbp-32]
    mov rdx, [rbp-48]
    call zcr_memcpy
    mov rax, [rbp-8]
    mov rcx, [rbp-56]
    add rax, rcx
    mov [rbp-104], rax
    mov rax, [rbp-104]
    mov rcx, 0
    mov [rax], cl
    mov rax, [rbp-56]
    mov rsp, rbp
    pop rbp
    ret

zcr_str_concat3:
    push rbp
    mov rbp, rsp
    sub rsp, 144
    mov [rbp-8], rdi
    mov [rbp-16], rsi
    mov [rbp-24], rdx
    mov [rbp-32], rcx
    mov [rbp-40], r8
zcr_str_concat3_L0:
    mov rdi, [rbp-24]
    call zcr_strlen
    mov [rbp-48], rax
    mov rdi, [rbp-32]
    call zcr_strlen
    mov [rbp-56], rax
    mov rdi, [rbp-40]
    call zcr_strlen
    mov [rbp-64], rax
    mov rax, [rbp-48]
    mov rcx, [rbp-56]
    add rax, rcx
    mov [rbp-72], rax
    mov rax, [rbp-72]
    mov rcx, [rbp-64]
    add rax, rcx
    mov [rbp-80], rax
    mov rax, [rbp-80]
    mov rcx, 1
    add rax, rcx
    mov [rbp-88], rax
    mov rax, [rbp-88]
    mov rcx, [rbp-16]
    cmp rax, rcx
    setg al
    movzx rax, al
    mov [rbp-96], rax
    mov rax, [rbp-96]
    test rax, rax
    jne zcr_str_concat3_L1
    jmp zcr_str_concat3_L2
zcr_str_concat3_L1:
    movabs rax, OFFSET .str1
    mov [rbp-104], rax
    mov rdi, [rbp-104]
    call zcr_eprint
    mov rax, 1
    mov [rbp-112], rax
    mov rdi, [rbp-112]
    call zcr_exit
zcr_str_concat3_L2:
    mov rdi, [rbp-8]
    mov rsi, [rbp-24]
    mov rdx, [rbp-48]
    call zcr_memcpy
    mov rax, [rbp-8]
    mov rcx, [rbp-48]
    add rax, rcx
    mov [rbp-120], rax
    mov rdi, [rbp-120]
    mov rsi, [rbp-32]
    mov rdx, [rbp-56]
    call zcr_memcpy
    mov rax, [rbp-8]
    mov rcx, [rbp-48]
    add rax, rcx
    mov [rbp-128], rax
    mov rax, [rbp-128]
    mov rcx, [rbp-56]
    add rax, rcx
    mov [rbp-136], rax
    mov rdi, [rbp-136]
    mov rsi, [rbp-40]
    mov rdx, [rbp-64]
    call zcr_memcpy
    mov rax, [rbp-8]
    mov rcx, [rbp-80]
    add rax, rcx
    mov [rbp-144], rax
    mov rax, [rbp-144]
    mov rcx, 0
    mov [rax], cl
    mov rax, [rbp-80]
    mov rsp, rbp
    pop rbp
    ret

zcr_str_append:
    push rbp
    mov rbp, rsp
    sub rsp, 96
    mov [rbp-8], rdi
    mov [rbp-16], rsi
    mov [rbp-24], rdx
    mov [rbp-32], rcx
zcr_str_append_L0:
    mov rdi, [rbp-32]
    call zcr_strlen
    mov [rbp-40], rax
    mov rax, [rbp-16]
    mov rcx, [rbp-40]
    add rax, rcx
    mov [rbp-48], rax
    mov rax, [rbp-48]
    mov rcx, [rbp-24]
    cmp rax, rcx
    setg al
    movzx rax, al
    mov [rbp-56], rax
    mov rax, [rbp-56]
    test rax, rax
    jne zcr_str_append_L1
    jmp zcr_str_append_L2
zcr_str_append_L1:
    movabs rax, OFFSET .str1
    mov [rbp-64], rax
    mov rdi, [rbp-64]
    call zcr_eprint
    mov rax, 1
    mov [rbp-72], rax
    mov rdi, [rbp-72]
    call zcr_exit
zcr_str_append_L2:
    mov rax, [rbp-8]
    mov rcx, [rbp-16]
    add rax, rcx
    mov [rbp-80], rax
    mov rdi, [rbp-80]
    mov rsi, [rbp-32]
    mov rdx, [rbp-40]
    call zcr_memcpy
    mov rax, [rbp-16]
    mov rcx, [rbp-40]
    add rax, rcx
    mov [rbp-88], rax
    mov rax, [rbp-88]
    mov rsp, rbp
    pop rbp
    ret

zcr_str_put_dec:
    push rbp
    mov rbp, rsp
    sub rsp, 256
    mov [rbp-8], rdi
    mov [rbp-16], rsi
    mov [rbp-24], rdx
    mov [rbp-32], rcx
zcr_str_put_dec_L0:
    lea rax, [rbp-248]
    mov [rbp-40], rax
    mov rax, 23
    mov [rbp-48], rax
    mov rax, [rbp-32]
    mov [rbp-56], rax
    mov rax, [rbp-56]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-64], rax
    mov rax, [rbp-64]
    test rax, rax
    jne zcr_str_put_dec_L1
    jmp zcr_str_put_dec_L2
zcr_str_put_dec_L1:
    mov rax, [rbp-16]
    mov rcx, 1
    add rax, rcx
    mov [rbp-72], rax
    mov rax, [rbp-72]
    mov rcx, [rbp-24]
    cmp rax, rcx
    setg al
    movzx rax, al
    mov [rbp-80], rax
    mov rax, [rbp-80]
    test rax, rax
    jne zcr_str_put_dec_L3
    jmp zcr_str_put_dec_L4
zcr_str_put_dec_L3:
    movabs rax, OFFSET .str1
    mov [rbp-88], rax
    mov rdi, [rbp-88]
    call zcr_eprint
    mov rax, 1
    mov [rbp-96], rax
    mov rdi, [rbp-96]
    call zcr_exit
zcr_str_put_dec_L4:
    mov rax, [rbp-8]
    mov rcx, [rbp-16]
    add rax, rcx
    mov [rbp-104], rax
    mov rax, [rbp-104]
    mov rcx, 48
    mov [rax], cl
    mov rax, [rbp-16]
    mov rcx, 1
    add rax, rcx
    mov [rbp-112], rax
    mov rax, [rbp-112]
    mov rsp, rbp
    pop rbp
    ret
zcr_str_put_dec_L2:
    jmp zcr_str_put_dec_L5
zcr_str_put_dec_L5:
    mov rax, [rbp-56]
    mov rcx, 0
    cmp rax, rcx
    setg al
    movzx rax, al
    mov [rbp-120], rax
    mov rax, [rbp-120]
    test rax, rax
    jne zcr_str_put_dec_L6
    jmp zcr_str_put_dec_L7
zcr_str_put_dec_L6:
    mov rax, [rbp-40]
    mov rcx, [rbp-48]
    add rax, rcx
    mov [rbp-128], rax
    mov rax, [rbp-56]
    mov rcx, 10
    cqo
    idiv rcx
    mov rax, rdx
    mov [rbp-136], rax
    mov rax, 48
    mov rcx, [rbp-136]
    add rax, rcx
    mov [rbp-144], rax
    mov rax, [rbp-128]
    mov rcx, [rbp-144]
    mov [rax], cl
    mov rax, [rbp-56]
    mov rcx, 10
    cqo
    idiv rcx
    mov [rbp-56], rax
    mov rax, [rbp-48]
    mov rcx, 1
    sub rax, rcx
    mov [rbp-48], rax
    jmp zcr_str_put_dec_L5
zcr_str_put_dec_L7:
    mov rax, 23
    mov rcx, [rbp-48]
    sub rax, rcx
    mov [rbp-152], rax
    mov rax, [rbp-16]
    mov rcx, [rbp-152]
    add rax, rcx
    mov [rbp-160], rax
    mov rax, [rbp-160]
    mov rcx, [rbp-24]
    cmp rax, rcx
    setg al
    movzx rax, al
    mov [rbp-168], rax
    mov rax, [rbp-168]
    test rax, rax
    jne zcr_str_put_dec_L8
    jmp zcr_str_put_dec_L9
zcr_str_put_dec_L8:
    movabs rax, OFFSET .str1
    mov [rbp-176], rax
    mov rdi, [rbp-176]
    call zcr_eprint
    mov rax, 1
    mov [rbp-184], rax
    mov rdi, [rbp-184]
    call zcr_exit
zcr_str_put_dec_L9:
    mov rax, [rbp-8]
    mov rcx, [rbp-16]
    add rax, rcx
    mov [rbp-192], rax
    mov rax, [rbp-40]
    mov rcx, [rbp-48]
    add rax, rcx
    mov [rbp-200], rax
    mov rax, [rbp-200]
    mov rcx, 1
    add rax, rcx
    mov [rbp-208], rax
    mov rdi, [rbp-192]
    mov rsi, [rbp-208]
    mov rdx, [rbp-152]
    call zcr_memcpy
    mov rax, [rbp-16]
    mov rcx, [rbp-152]
    add rax, rcx
    mov [rbp-216], rax
    mov rax, [rbp-216]
    mov rsp, rbp
    pop rbp
    ret

zcr_str_finish:
    push rbp
    mov rbp, rsp
    sub rsp, 32
    mov [rbp-8], rdi
    mov [rbp-16], rsi
    mov rax, [rbp-8]
    mov rcx, [rbp-16]
    add rax, rcx
    mov [rbp-24], rax
    mov rax, [rbp-24]
    mov rcx, 0
    mov [rax], cl
    mov rax, [rbp-16]
    mov rsp, rbp
    pop rbp
    ret

zcr_str_eq:
    push rbp
    mov rbp, rsp
    sub rsp, 128
    mov [rbp-8], rdi
    mov [rbp-16], rsi
zcr_str_eq_L0:
    mov rax, [rbp-8]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-24], rax
    mov rax, [rbp-24]
    test rax, rax
    jne zcr_str_eq_L1
    jmp zcr_str_eq_L2
zcr_str_eq_L1:
    mov rax, 1
    mov [rbp-32], rax
    jmp zcr_str_eq_L3
zcr_str_eq_L2:
    mov rax, [rbp-16]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-40], rax
    mov rax, [rbp-40]
    mov rcx, 0
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-32], rax
zcr_str_eq_L3:
    mov rax, [rbp-32]
    test rax, rax
    jne zcr_str_eq_L4
    jmp zcr_str_eq_L5
zcr_str_eq_L4:
    mov rax, [rbp-8]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne zcr_str_eq_L6
    jmp zcr_str_eq_L7
zcr_str_eq_L6:
    mov rax, [rbp-16]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-56], rax
    mov rax, [rbp-56]
    mov rcx, 0
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-64], rax
    jmp zcr_str_eq_L8
zcr_str_eq_L7:
    mov rax, 0
    mov [rbp-64], rax
zcr_str_eq_L8:
    mov rax, [rbp-64]
    test rax, rax
    jne zcr_str_eq_L9
    jmp zcr_str_eq_L10
zcr_str_eq_L9:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
zcr_str_eq_L10:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret
zcr_str_eq_L5:
    mov rax, 0
    mov [rbp-72], rax
    jmp zcr_str_eq_L11
zcr_str_eq_L11:
    mov rax, 1
    mov [rbp-80], rax
    mov rax, [rbp-80]
    test rax, rax
    jne zcr_str_eq_L12
    jmp zcr_str_eq_L13
zcr_str_eq_L12:
    mov rax, [rbp-8]
    mov rcx, [rbp-72]
    add rax, rcx
    mov [rbp-88], rax
    mov rax, [rbp-88]
    movzx rax, byte ptr [rax]
    mov [rbp-96], rax
    mov rax, [rbp-16]
    mov rcx, [rbp-72]
    add rax, rcx
    mov [rbp-104], rax
    mov rax, [rbp-104]
    movzx rax, byte ptr [rax]
    mov [rbp-112], rax
    mov rax, [rbp-96]
    mov rcx, [rbp-112]
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-120], rax
    mov rax, [rbp-120]
    test rax, rax
    jne zcr_str_eq_L14
    jmp zcr_str_eq_L15
zcr_str_eq_L14:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret
zcr_str_eq_L15:
    mov rax, [rbp-96]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-128], rax
    mov rax, [rbp-128]
    test rax, rax
    jne zcr_str_eq_L16
    jmp zcr_str_eq_L17
zcr_str_eq_L16:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
zcr_str_eq_L17:
    mov rax, [rbp-72]
    mov rcx, 1
    add rax, rcx
    mov [rbp-72], rax
    jmp zcr_str_eq_L11
zcr_str_eq_L13:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_str_cmp:
    push rbp
    mov rbp, rsp
    sub rsp, 128
    mov [rbp-8], rdi
    mov [rbp-16], rsi
zcr_str_cmp_L0:
    mov rax, [rbp-8]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-24], rax
    mov rax, [rbp-24]
    test rax, rax
    jne zcr_str_cmp_L1
    jmp zcr_str_cmp_L2
zcr_str_cmp_L1:
    mov rax, [rbp-16]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-32], rax
    mov rax, [rbp-32]
    test rax, rax
    jne zcr_str_cmp_L3
    jmp zcr_str_cmp_L4
zcr_str_cmp_L3:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret
zcr_str_cmp_L4:
    mov rax, 0
    mov rcx, 1
    sub rax, rcx
    mov [rbp-40], rax
    mov rax, [rbp-40]
    mov rsp, rbp
    pop rbp
    ret
zcr_str_cmp_L2:
    mov rax, [rbp-16]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne zcr_str_cmp_L5
    jmp zcr_str_cmp_L6
zcr_str_cmp_L5:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
zcr_str_cmp_L6:
    mov rax, 0
    mov [rbp-56], rax
    jmp zcr_str_cmp_L7
zcr_str_cmp_L7:
    mov rax, 1
    mov [rbp-64], rax
    mov rax, [rbp-64]
    test rax, rax
    jne zcr_str_cmp_L8
    jmp zcr_str_cmp_L9
zcr_str_cmp_L8:
    mov rax, [rbp-8]
    mov rcx, [rbp-56]
    add rax, rcx
    mov [rbp-72], rax
    mov rax, [rbp-72]
    movzx rax, byte ptr [rax]
    mov [rbp-80], rax
    mov rax, [rbp-16]
    mov rcx, [rbp-56]
    add rax, rcx
    mov [rbp-88], rax
    mov rax, [rbp-88]
    movzx rax, byte ptr [rax]
    mov [rbp-96], rax
    mov rax, [rbp-80]
    mov rcx, [rbp-96]
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-104], rax
    mov rax, [rbp-104]
    test rax, rax
    jne zcr_str_cmp_L10
    jmp zcr_str_cmp_L11
zcr_str_cmp_L10:
    mov rax, [rbp-80]
    mov rcx, [rbp-96]
    sub rax, rcx
    mov [rbp-112], rax
    mov rax, [rbp-112]
    mov rsp, rbp
    pop rbp
    ret
zcr_str_cmp_L11:
    mov rax, [rbp-80]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-120], rax
    mov rax, [rbp-120]
    test rax, rax
    jne zcr_str_cmp_L12
    jmp zcr_str_cmp_L13
zcr_str_cmp_L12:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret
zcr_str_cmp_L13:
    mov rax, [rbp-56]
    mov rcx, 1
    add rax, rcx
    mov [rbp-56], rax
    jmp zcr_str_cmp_L7
zcr_str_cmp_L9:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_str_starts:
    push rbp
    mov rbp, rsp
    sub rsp, 112
    mov [rbp-8], rdi
    mov [rbp-16], rsi
zcr_str_starts_L0:
    mov rax, [rbp-16]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-24], rax
    mov rax, [rbp-24]
    test rax, rax
    jne zcr_str_starts_L1
    jmp zcr_str_starts_L2
zcr_str_starts_L1:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
zcr_str_starts_L2:
    mov rax, [rbp-16]
    movzx rax, byte ptr [rax]
    mov [rbp-32], rax
    mov rax, [rbp-32]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-40], rax
    mov rax, [rbp-40]
    test rax, rax
    jne zcr_str_starts_L3
    jmp zcr_str_starts_L4
zcr_str_starts_L3:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
zcr_str_starts_L4:
    mov rax, [rbp-8]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne zcr_str_starts_L5
    jmp zcr_str_starts_L6
zcr_str_starts_L5:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret
zcr_str_starts_L6:
    mov rax, 0
    mov [rbp-56], rax
    jmp zcr_str_starts_L7
zcr_str_starts_L7:
    mov rax, 1
    mov [rbp-64], rax
    mov rax, [rbp-64]
    test rax, rax
    jne zcr_str_starts_L8
    jmp zcr_str_starts_L9
zcr_str_starts_L8:
    mov rax, [rbp-16]
    mov rcx, [rbp-56]
    add rax, rcx
    mov [rbp-72], rax
    mov rax, [rbp-72]
    movzx rax, byte ptr [rax]
    mov [rbp-80], rax
    mov rax, [rbp-80]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-88], rax
    mov rax, [rbp-88]
    test rax, rax
    jne zcr_str_starts_L10
    jmp zcr_str_starts_L11
zcr_str_starts_L10:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
zcr_str_starts_L11:
    mov rax, [rbp-8]
    mov rcx, [rbp-56]
    add rax, rcx
    mov [rbp-96], rax
    mov rax, [rbp-96]
    movzx rax, byte ptr [rax]
    mov [rbp-104], rax
    mov rax, [rbp-104]
    mov rcx, [rbp-80]
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-112], rax
    mov rax, [rbp-112]
    test rax, rax
    jne zcr_str_starts_L12
    jmp zcr_str_starts_L13
zcr_str_starts_L12:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret
zcr_str_starts_L13:
    mov rax, [rbp-56]
    mov rcx, 1
    add rax, rcx
    mov [rbp-56], rax
    jmp zcr_str_starts_L7
zcr_str_starts_L9:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

zcr_str_find:
    push rbp
    mov rbp, rsp
    sub rsp, 176
    mov [rbp-8], rdi
    mov [rbp-16], rsi
zcr_str_find_L0:
    mov rax, [rbp-16]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-24], rax
    mov rax, [rbp-24]
    test rax, rax
    jne zcr_str_find_L1
    jmp zcr_str_find_L2
zcr_str_find_L1:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret
zcr_str_find_L2:
    mov rax, [rbp-16]
    movzx rax, byte ptr [rax]
    mov [rbp-32], rax
    mov rax, [rbp-32]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-40], rax
    mov rax, [rbp-40]
    test rax, rax
    jne zcr_str_find_L3
    jmp zcr_str_find_L4
zcr_str_find_L3:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret
zcr_str_find_L4:
    mov rax, [rbp-8]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne zcr_str_find_L5
    jmp zcr_str_find_L6
zcr_str_find_L5:
    mov rax, 0
    mov rcx, 1
    sub rax, rcx
    mov [rbp-56], rax
    mov rax, [rbp-56]
    mov rsp, rbp
    pop rbp
    ret
zcr_str_find_L6:
    mov rax, 0
    mov [rbp-64], rax
    jmp zcr_str_find_L7
zcr_str_find_L7:
    mov rax, [rbp-8]
    mov rcx, [rbp-64]
    add rax, rcx
    mov [rbp-72], rax
    mov rax, [rbp-72]
    movzx rax, byte ptr [rax]
    mov [rbp-80], rax
    mov rax, [rbp-80]
    mov rcx, 0
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-88], rax
    mov rax, [rbp-88]
    test rax, rax
    jne zcr_str_find_L8
    jmp zcr_str_find_L9
zcr_str_find_L8:
    mov rax, 0
    mov [rbp-96], rax
    jmp zcr_str_find_L10
zcr_str_find_L10:
    mov rax, 1
    mov [rbp-104], rax
    mov rax, [rbp-104]
    test rax, rax
    jne zcr_str_find_L11
    jmp zcr_str_find_L12
zcr_str_find_L11:
    mov rax, [rbp-16]
    mov rcx, [rbp-96]
    add rax, rcx
    mov [rbp-112], rax
    mov rax, [rbp-112]
    movzx rax, byte ptr [rax]
    mov [rbp-120], rax
    mov rax, [rbp-120]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-128], rax
    mov rax, [rbp-128]
    test rax, rax
    jne zcr_str_find_L13
    jmp zcr_str_find_L14
zcr_str_find_L13:
    mov rax, [rbp-64]
    mov rsp, rbp
    pop rbp
    ret
zcr_str_find_L14:
    mov rax, [rbp-8]
    mov rcx, [rbp-64]
    add rax, rcx
    mov [rbp-136], rax
    mov rax, [rbp-136]
    mov rcx, [rbp-96]
    add rax, rcx
    mov [rbp-144], rax
    mov rax, [rbp-144]
    movzx rax, byte ptr [rax]
    mov [rbp-152], rax
    mov rax, [rbp-152]
    mov rcx, [rbp-120]
    cmp rax, rcx
    setne al
    movzx rax, al
    mov [rbp-160], rax
    mov rax, [rbp-160]
    test rax, rax
    jne zcr_str_find_L15
    jmp zcr_str_find_L16
zcr_str_find_L15:
    jmp zcr_str_find_L12
zcr_str_find_L16:
    mov rax, [rbp-96]
    mov rcx, 1
    add rax, rcx
    mov [rbp-96], rax
    jmp zcr_str_find_L10
zcr_str_find_L12:
    mov rax, [rbp-64]
    mov rcx, 1
    add rax, rcx
    mov [rbp-64], rax
    jmp zcr_str_find_L7
zcr_str_find_L9:
    mov rax, 0
    mov rcx, 1
    sub rax, rcx
    mov [rbp-168], rax
    mov rax, [rbp-168]
    mov rsp, rbp
    pop rbp
    ret

zcr_println:
    push rbp
    mov rbp, rsp
    sub rsp, 48
    mov [rbp-8], rdi
    mov rax, 1
    mov [rbp-16], rax
    mov rdi, [rbp-8]
    call zcr_strlen
    mov [rbp-24], rax
    mov rdi, [rbp-16]
    mov rsi, [rbp-8]
    mov rdx, [rbp-24]
    call zcr_write_n
    mov rax, 1
    mov [rbp-32], rax
    movabs rax, OFFSET .str0
    mov [rbp-40], rax
    mov rax, 1
    mov [rbp-48], rax
    mov rdi, [rbp-32]
    mov rsi, [rbp-40]
    mov rdx, [rbp-48]
    call zcr_write_n
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

count_lines:
    push rbp
    mov rbp, rsp
    sub rsp, 64
    mov [rbp-8], rdi
    mov [rbp-16], rsi
count_lines_L0:
    mov rax, 0
    mov [rbp-24], rax
    mov rax, 0
    mov [rbp-32], rax
    jmp count_lines_L1
count_lines_L1:
    mov rax, [rbp-24]
    mov rcx, [rbp-16]
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-40], rax
    mov rax, [rbp-40]
    test rax, rax
    jne count_lines_L2
    jmp count_lines_L3
count_lines_L2:
    mov rax, [rbp-8]
    mov rcx, [rbp-24]
    add rax, rcx
    mov [rbp-48], rax
    mov rax, [rbp-48]
    movzx rax, byte ptr [rax]
    mov [rbp-56], rax
    mov rax, [rbp-56]
    mov rcx, 10
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-64], rax
    mov rax, [rbp-64]
    test rax, rax
    jne count_lines_L4
    jmp count_lines_L5
count_lines_L4:
    mov rax, [rbp-32]
    mov rcx, 1
    add rax, rcx
    mov [rbp-32], rax
count_lines_L5:
    mov rax, [rbp-24]
    mov rcx, 1
    add rax, rcx
    mov [rbp-24], rax
    jmp count_lines_L1
count_lines_L3:
    mov rax, [rbp-32]
    mov rsp, rbp
    pop rbp
    ret

is_space:
    push rbp
    mov rbp, rsp
    sub rsp, 48
    mov [rbp-8], rdi
is_space_L0:
    mov rax, [rbp-8]
    mov rcx, 32
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-16], rax
    mov rax, [rbp-16]
    test rax, rax
    jne is_space_L1
    jmp is_space_L2
is_space_L1:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
is_space_L2:
    mov rax, [rbp-8]
    mov rcx, 10
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-24], rax
    mov rax, [rbp-24]
    test rax, rax
    jne is_space_L3
    jmp is_space_L4
is_space_L3:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
is_space_L4:
    mov rax, [rbp-8]
    mov rcx, 9
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-32], rax
    mov rax, [rbp-32]
    test rax, rax
    jne is_space_L5
    jmp is_space_L6
is_space_L5:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
is_space_L6:
    mov rax, [rbp-8]
    mov rcx, 13
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-40], rax
    mov rax, [rbp-40]
    test rax, rax
    jne is_space_L7
    jmp is_space_L8
is_space_L7:
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
is_space_L8:
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

count_words:
    push rbp
    mov rbp, rsp
    sub rsp, 80
    mov [rbp-8], rdi
    mov [rbp-16], rsi
count_words_L0:
    mov rax, 0
    mov [rbp-24], rax
    mov rax, 0
    mov [rbp-32], rax
    mov rax, 0
    mov [rbp-40], rax
    jmp count_words_L1
count_words_L1:
    mov rax, [rbp-24]
    mov rcx, [rbp-16]
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-48], rax
    mov rax, [rbp-48]
    test rax, rax
    jne count_words_L2
    jmp count_words_L3
count_words_L2:
    mov rax, [rbp-8]
    mov rcx, [rbp-24]
    add rax, rcx
    mov [rbp-56], rax
    mov rax, [rbp-56]
    movzx rax, byte ptr [rax]
    mov [rbp-64], rax
    mov rdi, [rbp-64]
    call is_space
    mov [rbp-72], rax
    mov rax, [rbp-72]
    test rax, rax
    jne count_words_L4
    jmp count_words_L5
count_words_L4:
    mov rax, 0
    mov [rbp-40], rax
    jmp count_words_L6
count_words_L5:
    mov rax, [rbp-40]
    mov rcx, 0
    cmp rax, rcx
    sete al
    movzx rax, al
    mov [rbp-80], rax
    mov rax, [rbp-80]
    test rax, rax
    jne count_words_L7
    jmp count_words_L8
count_words_L7:
    mov rax, [rbp-32]
    mov rcx, 1
    add rax, rcx
    mov [rbp-32], rax
    mov rax, 1
    mov [rbp-40], rax
count_words_L8:
count_words_L6:
    mov rax, [rbp-24]
    mov rcx, 1
    add rax, rcx
    mov [rbp-24], rax
    jmp count_words_L1
count_words_L3:
    mov rax, [rbp-32]
    mov rsp, rbp
    pop rbp
    ret

main:
    push rbp
    mov rbp, rsp
    sub rsp, 65648
main_L0:
    lea rax, [rbp-65640]
    mov [rbp-8], rax
    movabs rax, OFFSET .str2
    mov [rbp-16], rax
    mov rax, 65536
    mov [rbp-24], rax
    mov rdi, [rbp-16]
    mov rsi, [rbp-8]
    mov rdx, [rbp-24]
    call zcr_readfile
    mov [rbp-32], rax
    mov rax, [rbp-32]
    mov rcx, 0
    cmp rax, rcx
    setl al
    movzx rax, al
    mov [rbp-40], rax
    mov rax, [rbp-40]
    test rax, rax
    jne main_L1
    jmp main_L2
main_L1:
    movabs rax, OFFSET .str3
    mov [rbp-48], rax
    mov rdi, [rbp-48]
    call zcr_eprintln
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
main_L2:
    mov rax, [rbp-32]
    mov rcx, 65536
    cmp rax, rcx
    setg al
    movzx rax, al
    mov [rbp-56], rax
    mov rax, [rbp-56]
    test rax, rax
    jne main_L3
    jmp main_L4
main_L3:
    movabs rax, OFFSET .str4
    mov [rbp-64], rax
    mov rdi, [rbp-64]
    call zcr_eprintln
    mov rax, 1
    mov rsp, rbp
    pop rbp
    ret
main_L4:
    mov rdi, [rbp-32]
    call zcr_putn
    movabs rax, OFFSET .str5
    mov [rbp-72], rax
    mov rdi, [rbp-72]
    call zcr_print
    mov rdi, [rbp-8]
    mov rsi, [rbp-32]
    call count_lines
    mov [rbp-80], rax
    mov rdi, [rbp-80]
    call zcr_putn
    movabs rax, OFFSET .str6
    mov [rbp-88], rax
    mov rdi, [rbp-88]
    call zcr_print
    mov rdi, [rbp-8]
    mov rsi, [rbp-32]
    call count_words
    mov [rbp-96], rax
    mov rdi, [rbp-96]
    call zcr_putn
    movabs rax, OFFSET .str7
    mov [rbp-104], rax
    mov rdi, [rbp-104]
    call zcr_println
    mov rax, 0
    mov rsp, rbp
    pop rbp
    ret

.data
.str0:
    .ascii "\n\000"
.str1:
    .ascii "zincar: string buffer overflow\n\000"
.str2:
    .ascii "README.md\000"
.str3:
    .ascii "read failed: README.md\000"
.str4:
    .ascii "README.md: file too large (limit 64 KiB)\000"
.str5:
    .ascii " bytes, \000"
.str6:
    .ascii " lines, \000"
.str7:
    .ascii " words\000"
