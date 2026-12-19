# Reference assembly listing (non-normative) for as0.
# The bootstrap input is as0.hex1; no step or test invokes an assembler on this file.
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
    sub rsp, 0x14100
    mov r15, rsp
    xor r12d, r12d
read_loop:
    cmp r12d, 0x10000
    jae fail
    mov eax, 0
    mov rdi, r13
    lea rsi, [r15 + r12]
    mov edx, 0x10000
    sub edx, r12d
    syscall
    test rax, rax
    js fail
    jz read_done
    add r12, rax
    jmp read_loop
read_done:
    lea r10, [r15 + r12]
    mov r13, r15
    xor r12d, r12d
    xor ebx, ebx
    xor ebp, ebp
    mov dword ptr [r15 + 0x14080], 0
    mov dword ptr [r15 + 0x14084], 0
parse_loop:
    call next_token
    test rdx, rdx
    jz parse_done
    movzx eax, byte ptr [rsi + rdx - 1]
    cmp al, ':'
    je do_label
    cmp rdx, 3
    jne try_syscall
    cmp byte ptr [rsi], 'm'
    jne try_xor
    cmp byte ptr [rsi + 1], 'o'
    jne try_xor
    cmp byte ptr [rsi + 2], 'v'
    je do_mov
try_xor:
    cmp byte ptr [rsi], 'x'
    jne try_syscall
    cmp byte ptr [rsi + 1], 'o'
    jne try_syscall
    cmp byte ptr [rsi + 2], 'r'
    je do_xor
try_syscall:
    cmp rdx, 7
    jne try_data
    cmp byte ptr [rsi], 's'
    jne try_data
    cmp byte ptr [rsi + 1], 'y'
    jne try_data
    cmp byte ptr [rsi + 2], 's'
    jne try_data
    cmp byte ptr [rsi + 3], 'c'
    jne try_data
    cmp byte ptr [rsi + 4], 'a'
    jne try_data
    cmp byte ptr [rsi + 5], 'l'
    jne try_data
    cmp byte ptr [rsi + 6], 'l'
    jne try_data
    mov eax, 0x0f
    call emit_code_byte
    mov eax, 0x05
    call emit_code_byte
    jmp parse_loop
try_data:
    cmp rdx, 5
    jne try_ascii
    cmp byte ptr [rsi], '.'
    jne try_ascii
    cmp byte ptr [rsi + 1], 'd'
    jne try_ascii
    cmp byte ptr [rsi + 2], 'a'
    jne try_ascii
    cmp byte ptr [rsi + 3], 't'
    jne try_ascii
    cmp byte ptr [rsi + 4], 'a'
    jne try_ascii
    mov ebp, 1
    jmp parse_loop
try_ascii:
    cmp rdx, 6
    jne fail
    cmp byte ptr [rsi], '.'
    jne fail
    cmp byte ptr [rsi + 1], 'a'
    jne fail
    cmp byte ptr [rsi + 2], 's'
    jne fail
    cmp byte ptr [rsi + 3], 'c'
    jne fail
    cmp byte ptr [rsi + 4], 'i'
    jne fail
    cmp byte ptr [rsi + 5], 'i'
    jne fail
    call parse_string
    jmp parse_loop
do_label:
    dec rdx
    test rdx, rdx
    jz fail
    cmp rdx, 15
    ja fail
    mov eax, dword ptr [r15 + 0x14080]
    cmp eax, 64
    jae fail
    mov rdi, rax
    shl rdi, 5
    add rdi, r15
    add rdi, 0x13000
    mov qword ptr [rdi], 0
    mov qword ptr [rdi + 8], 0
    xor ecx, ecx
dl_copy:
    cmp rcx, rdx
    jae dl_done
    mov r11b, byte ptr [rsi + rcx]
    mov byte ptr [rdi + rcx], r11b
    inc rcx
    jmp dl_copy
dl_done:
    mov eax, r12d
    test ebp, ebp
    jz dl_off
    mov eax, ebx
dl_off:
    mov dword ptr [rdi + 16], eax
    mov dword ptr [rdi + 20], edx
    mov dword ptr [rdi + 24], ebp
    inc dword ptr [r15 + 0x14080]
    jmp parse_loop
do_mov:
    call next_token
    test rdx, rdx
    jz fail
    call parse_reg
    mov r9d, eax
    call next_token
    test rdx, rdx
    jz fail
    mov eax, r9d
    add eax, 0xb8
    call emit_code_byte
    movzx eax, byte ptr [rsi]
    cmp al, '0'
    jb mov_label
    cmp al, '9'
    ja mov_label
    call parse_number
    mov r8d, eax
    call emit_u32_code
    jmp parse_loop
mov_label:
    mov eax, dword ptr [r15 + 0x14084]
    cmp eax, 128
    jae fail
    mov rdi, rax
    shl rdi, 4
    add rdi, r15
    add rdi, 0x13800
    mov qword ptr [rdi], rsi
    mov dword ptr [rdi + 8], edx
    mov dword ptr [rdi + 12], r12d
    inc dword ptr [r15 + 0x14084]
    xor r8d, r8d
    call emit_u32_code
    jmp parse_loop
do_xor:
    call next_token
    test rdx, rdx
    jz fail
    call parse_reg
    mov r9d, eax
    call next_token
    test rdx, rdx
    jz fail
    call parse_reg
    mov r8d, eax
    mov eax, 0x31
    call emit_code_byte
    mov eax, r8d
    shl eax, 3
    or eax, r9d
    or eax, 0xc0
    call emit_code_byte
    jmp parse_loop
parse_done:
    xor r9d, r9d
resolve_loop:
    cmp r9d, dword ptr [r15 + 0x14084]
    jae resolve_done
    mov rdi, r9
    shl rdi, 4
    add rdi, r15
    add rdi, 0x13800
    mov rsi, qword ptr [rdi]
    mov edx, dword ptr [rdi + 8]
    mov r8d, dword ptr [rdi + 12]
    xor ecx, ecx
rs_loop:
    cmp ecx, dword ptr [r15 + 0x14080]
    jae fail
    mov rdi, rcx
    shl rdi, 5
    add rdi, r15
    add rdi, 0x13000
    cmp dword ptr [rdi + 20], edx
    jne rs_next
    xor r11d, r11d
rs_cmp:
    cmp r11d, edx
    jae rs_found
    mov al, byte ptr [rdi + r11]
    cmp al, byte ptr [rsi + r11]
    jne rs_next
    inc r11d
    jmp rs_cmp
rs_next:
    inc ecx
    jmp rs_loop
rs_found:
    mov eax, dword ptr [rdi + 16]
    add eax, 120
    add eax, 0x400000
    cmp dword ptr [rdi + 24], 0
    je rs_now
    add eax, r12d
rs_now:
    lea rdi, [r15 + 0x10000 + r8]
    mov dword ptr [rdi], eax
    inc r9d
    jmp resolve_loop
resolve_done:
    lea rsi, [rip + elf_template]
    lea rdi, [r15 + 0x14000]
    mov ecx, 120
    cld
    rep movsb
    mov eax, 120
    add eax, r12d
    add eax, ebx
    lea rdi, [r15 + 0x14000]
    mov dword ptr [rdi + 0x60], eax
    mov dword ptr [rdi + 0x64], 0
    mov dword ptr [rdi + 0x68], eax
    mov dword ptr [rdi + 0x6c], 0
    lea rsi, [r15 + 0x14000]
    mov edx, 120
    call write_all
    lea rsi, [r15 + 0x10000]
    mov edx, r12d
    call write_all
    lea rsi, [r15 + 0x12000]
    mov edx, ebx
    call write_all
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
next_token:
nt_loop:
    cmp r13, r10
    jae nt_end
    movzx eax, byte ptr [r13]
    cmp al, 32
    jbe nt_adv
    cmp al, ','
    je nt_adv
    cmp al, ';'
    je nt_comment
    cmp al, '#'
    je nt_comment
    jmp nt_start
nt_adv:
    inc r13
    jmp nt_loop
nt_comment:
    inc r13
nt_cloop:
    cmp r13, r10
    jae nt_end
    cmp byte ptr [r13], 10
    je nt_adv
    inc r13
    jmp nt_cloop
nt_start:
    mov rsi, r13
nt_scan:
    cmp r13, r10
    jae nt_done
    movzx eax, byte ptr [r13]
    cmp al, 32
    jbe nt_done
    cmp al, ','
    je nt_done
    cmp al, ';'
    je nt_done
    cmp al, '#'
    je nt_done
    inc r13
    jmp nt_scan
nt_done:
    mov rdx, r13
    sub rdx, rsi
    ret
nt_end:
    xor edx, edx
    ret
parse_reg:
    cmp rdx, 3
    jne fail
    lea rdi, [rip + reg_table]
    xor eax, eax
pr_loop:
    cmp eax, 8
    jae fail
    mov ecx, eax
    shl ecx, 2
    mov r11b, byte ptr [rdi + rcx]
    cmp r11b, byte ptr [rsi]
    jne pr_next
    mov r11b, byte ptr [rdi + rcx + 1]
    cmp r11b, byte ptr [rsi + 1]
    jne pr_next
    mov r11b, byte ptr [rdi + rcx + 2]
    cmp r11b, byte ptr [rsi + 2]
    jne pr_next
    ret
pr_next:
    inc eax
    jmp pr_loop
parse_number:
    xor eax, eax
    xor ecx, ecx
pnum_loop:
    cmp rcx, rdx
    jae pnum_done
    movzx edi, byte ptr [rsi + rcx]
    sub edi, '0'
    cmp edi, 9
    ja fail
    imul eax, eax, 10
    add eax, edi
    inc rcx
    jmp pnum_loop
pnum_done:
    ret
parse_string:
ps_skip:
    cmp r13, r10
    jae fail
    movzx eax, byte ptr [r13]
    cmp al, ' '
    je ps_sp
    cmp al, 9
    je ps_sp
    jmp ps_expect
ps_sp:
    inc r13
    jmp ps_skip
ps_expect:
    cmp al, '"'
    jne fail
    inc r13
ps_loop:
    cmp r13, r10
    jae fail
    movzx eax, byte ptr [r13]
    inc r13
    cmp al, '"'
    je ps_done
    cmp al, 92
    jne ps_emit
    cmp r13, r10
    jae fail
    movzx eax, byte ptr [r13]
    inc r13
    cmp al, 'n'
    je ps_esc_n
    cmp al, '0'
    je ps_esc_0
    cmp al, 't'
    je ps_esc_t
    cmp al, 'r'
    je ps_esc_r
    cmp al, 92
    je ps_emit
    cmp al, '"'
    je ps_emit
    jmp fail
ps_esc_n:
    mov al, 10
    jmp ps_emit
ps_esc_0:
    xor eax, eax
    jmp ps_emit
ps_esc_t:
    mov al, 9
    jmp ps_emit
ps_esc_r:
    mov al, 13
    jmp ps_emit
ps_emit:
    call emit_cur_byte
    jmp ps_loop
ps_done:
    ret
emit_cur_byte:
    test ebp, ebp
    jnz ecu_data
    jmp emit_code_byte
ecu_data:
    jmp emit_data_byte
emit_code_byte:
    cmp r12, 0x2000
    jae fail
    mov byte ptr [r15 + 0x10000 + r12], al
    inc r12
    ret
emit_data_byte:
    cmp rbx, 0x1000
    jae fail
    mov byte ptr [r15 + 0x12000 + rbx], al
    inc rbx
    ret
emit_u32_code:
    mov ecx, 4
eu_loop:
    mov al, r8b
    call emit_code_byte
    shr r8d, 8
    dec ecx
    jnz eu_loop
    ret
write_all:
    test rdx, rdx
    jz wa_ret
wa_loop:
    mov eax, 1
    mov rdi, r14
    syscall
    test rax, rax
    jle fail
    add rsi, rax
    sub rdx, rax
    jnz wa_loop
wa_ret:
    ret
reg_table:
    .ascii "eax\0ecx\0edx\0ebx\0esp\0ebp\0esi\0edi\0"
elf_template:
    .byte 0x7f, 0x45, 0x4c, 0x46, 0x02, 0x01, 0x01, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x02, 0x00, 0x3e, 0x00, 0x01, 0x00, 0x00, 0x00
    .byte 0x78, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x38, 0x00, 0x01, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x01, 0x00, 0x00, 0x00, 0x05, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x40, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
    .byte 0x00, 0x00, 0x00, 0x00, 0x00, 0x10, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00
