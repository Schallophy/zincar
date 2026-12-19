# Reference assembly listing (non-normative) for hex1.
# The bootstrap input is hex1.hex; no step or test invokes an assembler on this file.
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
    sub rsp, 0x21600
    mov r15, rsp
    xor r12d, r12d
read_loop:
    cmp r12d, 0x20000
    jae fail
    mov eax, 0
    mov rdi, r13
    lea rsi, [r15 + r12]
    mov edx, 0x20000
    sub edx, r12d
    syscall
    test rax, rax
    js fail
    jz read_done
    add r12, rax
    jmp read_loop
read_done:
    lea r10, [r15 + r12]
    lea rbp, [r15 + 0x20000]
    xor ebx, ebx
    xor r12d, r12d
    xor r9d, r9d
    mov r13, r15
pass1_loop:
    call skip_ws
    cmp r13, r10
    jae pass1_done
    movzx eax, byte ptr [r13]
    cmp al, ':'
    je p1_label
    cmp al, '@'
    je p1_ref
    call parse_hex_byte
    inc r12d
    jmp pass1_loop
p1_label:
    inc r13
    call scan_name
    cmp ebx, 64
    jae fail
    mov rdi, rbx
    imul rdi, rdi, 24
    add rdi, rbp
    mov qword ptr [rdi], 0
    mov qword ptr [rdi + 8], 0
    xor ecx, ecx
copy_name1:
    cmp rcx, rdx
    jae copy_name1_done
    mov r11b, byte ptr [rsi + rcx]
    mov byte ptr [rdi + rcx], r11b
    inc rcx
    jmp copy_name1
copy_name1_done:
    mov dword ptr [rdi + 16], r12d
    mov dword ptr [rdi + 20], edx
    inc ebx
    jmp pass1_loop
p1_ref:
    inc r13
    call scan_name
    add r12d, 4
    jmp pass1_loop
pass1_done:
    mov r13, r15
    xor r12d, r12d
pass2_loop:
    call skip_ws
    cmp r13, r10
    jae pass2_done
    movzx eax, byte ptr [r13]
    cmp al, ':'
    je p2_label
    cmp al, '@'
    je p2_ref
    call parse_hex_byte
    call emit_byte
    inc r12d
    jmp pass2_loop
p2_label:
    inc r13
    call scan_name
    jmp pass2_loop
p2_ref:
    inc r13
    call scan_name
    call find_symbol
    add eax, 0x400000
    mov r8d, eax
    mov al, r8b
    call emit_byte
    shr r8d, 8
    mov al, r8b
    call emit_byte
    shr r8d, 8
    mov al, r8b
    call emit_byte
    shr r8d, 8
    mov al, r8b
    call emit_byte
    add r12d, 4
    jmp pass2_loop
pass2_done:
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
skip_ws:
sw_loop:
    cmp r13, r10
    jae sw_ret
    movzx eax, byte ptr [r13]
    cmp al, 32
    ja sw_maybe_comment
    inc r13
    jmp sw_loop
sw_maybe_comment:
    cmp al, '#'
    jne sw_ret
    inc r13
sw_comment:
    cmp r13, r10
    jae sw_ret
    cmp byte ptr [r13], 10
    je sw_comment_end
    inc r13
    jmp sw_comment
sw_comment_end:
    inc r13
    jmp sw_loop
sw_ret:
    ret
scan_name:
    mov rsi, r13
sn_loop:
    cmp r13, r10
    jae sn_done
    movzx eax, byte ptr [r13]
    cmp al, 32
    jbe sn_done
    cmp al, '#'
    je sn_done
    inc r13
    jmp sn_loop
sn_done:
    mov rdx, r13
    sub rdx, rsi
    test rdx, rdx
    jz fail
    cmp rdx, 15
    ja fail
    ret
parse_hex_byte:
    lea rax, [r13 + 2]
    cmp rax, r10
    ja fail
    movzx eax, byte ptr [r13]
    call nibble
    mov ecx, eax
    movzx eax, byte ptr [r13 + 1]
    call nibble
    shl ecx, 4
    or eax, ecx
    add r13, 2
    ret
nibble:
    cmp al, '0'
    jb nib_lower
    cmp al, '9'
    ja nib_lower
    sub al, '0'
    movzx eax, al
    ret
nib_lower:
    cmp al, 'a'
    jb nib_upper
    cmp al, 'f'
    ja nib_upper
    sub al, 'a' - 10
    movzx eax, al
    ret
nib_upper:
    cmp al, 'A'
    jb fail
    cmp al, 'F'
    ja fail
    sub al, 'A' - 10
    movzx eax, al
    ret
find_symbol:
    xor ecx, ecx
fs_loop:
    cmp ecx, ebx
    jae fail
    mov rdi, rcx
    imul rdi, rdi, 24
    add rdi, rbp
    cmp dword ptr [rdi + 20], edx
    jne fs_next
    xor r8d, r8d
fs_cmp:
    cmp r8d, edx
    jae fs_found
    mov r11b, byte ptr [rdi + r8]
    cmp r11b, byte ptr [rsi + r8]
    jne fs_next
    inc r8d
    jmp fs_cmp
fs_found:
    mov eax, dword ptr [rdi + 16]
    ret
fs_next:
    inc ecx
    jmp fs_loop
emit_byte:
    mov byte ptr [r15 + 0x20600 + r9], al
    inc r9d
    cmp r9d, 4096
    jb eb_ret
    call flush_out
eb_ret:
    ret
flush_out:
    mov edx, r9d
    lea rsi, [r15 + 0x20600]
fo_loop:
    test edx, edx
    jz fo_done
    mov eax, 1
    mov rdi, r14
    syscall
    test rax, rax
    jle fail
    add rsi, rax
    sub edx, eax
    jmp fo_loop
fo_done:
    xor r9d, r9d
    ret
