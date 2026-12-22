# Reference assembly listing (non-normative) for hex0.
# The bootstrap input is hex0.hex; no step or test invokes an assembler on this file.
.intel_syntax noprefix
.text
.global _start
_start:
    cmp qword ptr [rsp], 3
    jne usage
    mov rdi, qword ptr [rsp + 16]
    xor esi, esi
    mov eax, 2
    syscall
    test rax, rax
    js fail
    mov r13, rax
    mov rdi, qword ptr [rsp + 24]
    mov esi, 0x1ed
    mov eax, 85
    syscall
    test rax, rax
    js fail
    mov r14, rax
    sub rsp, 8192
    mov r15, rsp
    xor ebx, ebx
    dec ebx
    xor ebp, ebp
    xor r9d, r9d
read_loop:
    mov eax, 0
    mov rdi, r13
    mov rsi, r15
    mov edx, 4096
    syscall
    test rax, rax
    js fail
    jz eof
    mov r10, rax
    xor r8d, r8d
next_byte:
    cmp r8, r10
    jae read_loop
    movzx eax, byte ptr [r15 + r8]
    inc r8
    test ebp, ebp
    jz not_comment
    cmp al, 10
    jne next_byte
    xor ebp, ebp
    jmp next_byte
not_comment:
    cmp al, '#'
    jne check_space
    mov ebp, 1
    jmp next_byte
check_space:
    cmp al, 32
    je next_byte
    cmp al, 9
    je next_byte
    cmp al, 10
    je next_byte
    cmp al, 13
    je next_byte
    cmp al, '0'
    jb not_digit
    cmp al, '9'
    ja not_digit
    sub al, '0'
    jmp have_nibble
not_digit:
    cmp al, 'a'
    jb not_lower
    cmp al, 'f'
    ja not_lower
    sub al, 'a' - 10
    jmp have_nibble
not_lower:
    cmp al, 'A'
    jb fail
    cmp al, 'F'
    ja fail
    sub al, 'A' - 10
have_nibble:
    movzx ecx, al
    cmp ebx, 0
    jge second_nibble
    mov ebx, ecx
    jmp next_byte
second_nibble:
    shl ebx, 4
    or ebx, ecx
    mov eax, ebx
    mov byte ptr [r15 + 4096 + r9], al
    inc r9d
    mov ebx, -1
    cmp r9d, 4096
    jb next_byte
    call flush_out
    jmp next_byte
eof:
    cmp ebx, 0
    jge fail
    call flush_out
    xor edi, edi
    jmp exit
usage:
    mov edi, 2
    jmp exit
fail:
    mov edi, 1
exit:
    mov eax, 60
    syscall
flush_out:
    mov edx, r9d
    lea rsi, [r15 + 4096]
flush_loop:
    test edx, edx
    jz flush_done
    mov eax, 1
    mov rdi, r14
    syscall
    test rax, rax
    jle fail
    add rsi, rax
    sub edx, eax
    jmp flush_loop
flush_done:
    xor r9d, r9d
    ret
