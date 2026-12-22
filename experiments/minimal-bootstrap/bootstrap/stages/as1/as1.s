# Authoring listing for as1, derived from as0. Replay uses as1.hex1 only.
# The listing includes all behavior used to generate the normative bytes.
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
    mov r14, qword ptr [rsp + 24]
    # Read source into an independent growable mapping. Freeze its address
    # before parsing so fixup names can refer to it without copies.
    mov ebp, 4096
    mov rsi, rbp
    call map_scratch
    mov r15, rax
    xor r12d, r12d
read_loop:
    cmp r12, rbp
    jb read_space
    lea rdx, [rbp + rbp]
    test rdx, rdx
    js fail
    mov rdi, r15
    mov rsi, rbp
    mov r10d, 1
    mov eax, 25
    syscall
    test rax, rax
    js fail
    mov r15, rax
    mov rbp, rdx
read_space:
    xor eax, eax
    mov rdi, r13
    lea rsi, [r15 + r12]
    mov rdx, rbp
    sub rdx, r12
    syscall
    cmp rax, -4
    je read_loop
    test rax, rax
    js fail
    jz read_done
    add r12, rax
    jmp read_loop
read_done:
    mov eax, 3
    mov rdi, r13
    syscall
    test rax, rax
    js fail
    mov r13, r15
    # At least two input bytes per table entry; the address space, not a
    # preset file size, determines the limit. mmap reserves lazily.
    mov rbp, r12
    shr rbp, 1
    inc rbp
    imul rsi, rbp, 48
    jo fail
    add rsi, 0x3100
    jo fail
    # No accepted instruction emits more than twice its source byte
    # count. Reserve two source-sized output regions by that bound.
    imul rdx, r12, 4
    jo fail
    add rsi, rdx
    jo fail
    call map_scratch
    mov r15, rax
    lea r10, [r13 + r12]
    shl rbp, 5
    lea rax, [r15 + rbp + 0x3100]
    mov qword ptr [r15 + 0x3088], rax
    shr rbp, 1
    add rax, rbp
    mov qword ptr [r15 + 0x3090], rax
    lea rdx, [r12*2]
    mov qword ptr [r15 + 0x30a0], rdx
    add rax, rdx
    mov qword ptr [r15 + 0x3098], rax
    xor r12d, r12d
    xor ebx, ebx
    xor ebp, ebp
    jmp parse_loop
map_scratch:
    mov eax, 9
    xor edi, edi
    mov edx, 3
    mov r10d, 34
    mov r8, -1
    xor r9d, r9d
    syscall
    test rax, rax
    js fail
    ret
parse_loop:

    call next_token
    test rdx, rdx
    jz parse_done
    movzx eax, byte ptr [rsi + rdx - 1]
    cmp al, ':'
    je do_label
    cmp rdx, 2
    je try_branch2
    cmp rdx, 4
    je try_call
    cmp rdx, 5
    je try_byte
    jmp try_mov
try_branch2:
    cmp word ptr [rsi], 0x7a6a  # jz
    jne fail
    mov r8d, 0x84
    jmp branch_cond
try_call:
    cmp dword ptr [rsi], 0x6c6c6163  # call
    jne fail
    mov eax, 0xe8
    jmp branch_opcode
try_byte:
    cmp dword ptr [rsi], 0x7479622e  # .byt
    jne try_data
    cmp byte ptr [rsi + 4], 101  # e
    jne fail
    call next_token
    test rdx, rdx
    jz fail
    cmp rdx, 3
    ja fail
    call parse_number
    cmp eax, 255
    ja fail
    call emit_cur_byte
    jmp parse_loop
try_mov:
    cmp rdx, 3
    jne try_syscall
    cmp word ptr [rsi], 0x6d6a  # jm
    jne try_jnz
    cmp byte ptr [rsi + 2], 112  # p
    jne fail
    mov eax, 0xe9
    jmp branch_opcode
try_jnz:
    cmp word ptr [rsi], 0x6e6a  # jn
    jne try_ret
    cmp byte ptr [rsi + 2], 122  # z
    jne fail
    mov r8d, 0x85
    jmp branch_cond
try_ret:
    cmp word ptr [rsi], 0x6572  # re
    jne try_mov_opcode
    cmp byte ptr [rsi + 2], 116  # t
    jne fail
    mov eax, 0xc3
    call emit_code_byte
    jmp parse_loop
try_mov_opcode:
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
    mov eax, dword ptr [r15 + 0x3080]
    cmp eax, -1
    je fail
    xor r9d, r9d
dl_unique:
    cmp r9d, eax
    jae dl_insert
    mov rdi, r9
    shl rdi, 5
    lea rdi, [r15 + rdi + 0x3100]
    cmp edx, dword ptr [rdi + 20]
    jne dl_advance
    xor ecx, ecx
dl_match:
    cmp rcx, rdx
    jae fail
    mov r11b, byte ptr [rsi + rcx]
    cmp r11b, byte ptr [rdi + rcx]
    jne dl_advance
    inc rcx
    jmp dl_match
dl_advance:
    inc r9d
    jmp dl_unique
dl_insert:
    mov rdi, rax
    shl rdi, 5
    add rdi, r15
    add rdi, 0x3100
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
    inc dword ptr [r15 + 0x3080]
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
    xor r9d, r9d
    jmp record_fixup
branch_cond:
    mov eax, 0x0f
    call emit_code_byte
    mov eax, r8d
branch_opcode:
    call emit_code_byte
    call next_token
    test rdx, rdx
    jz fail
    mov r9d, 0x80000000
record_fixup:
    cmp rdx, 15
    ja fail
    mov eax, dword ptr [r15 + 0x3084]
    mov rdi, rax
    shl rdi, 4
    add rdi, qword ptr [r15 + 0x3088]
    mov qword ptr [rdi], rsi
    mov dword ptr [rdi + 8], edx
    or r9d, r12d
    mov dword ptr [rdi + 12], r9d
    inc dword ptr [r15 + 0x3084]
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
    lea rax, [r12 + rbx + 120 + 0x400000]
    mov edx, 0xffffffff
    cmp rax, rdx
    ja fail
    xor r9d, r9d
resolve_loop:
    cmp r9d, dword ptr [r15 + 0x3084]
    jae resolve_done
    mov rdi, r9
    shl rdi, 4
    add rdi, qword ptr [r15 + 0x3088]
    mov rsi, qword ptr [rdi]
    mov edx, dword ptr [rdi + 8]
    mov r8d, dword ptr [rdi + 12]
    xor ecx, ecx
rs_loop:
    cmp ecx, dword ptr [r15 + 0x3080]
    jae fail
    mov rdi, rcx
    shl rdi, 5
    add rdi, r15
    add rdi, 0x3100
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
    test r8d, r8d
    jns rs_absolute
    and r8d, 0x7fffffff
    cmp dword ptr [rdi + 24], 0
    jne fail
    # Offsets are restricted by the rel32 record and 32-bit absolute
    # addresses, not by a preset assembly buffer size.
    mov eax, dword ptr [rdi + 16]
    sub eax, r8d
    sub eax, 4
    jmp rs_now
rs_absolute:
    mov eax, dword ptr [rdi + 16]
    add eax, 120
    add eax, 0x400000
    cmp dword ptr [rdi + 24], 0
    je rs_now
    add eax, r12d
rs_now:
    mov rdi, qword ptr [r15 + 0x3090]
    mov dword ptr [rdi + r8], eax
    inc r9d
    jmp resolve_loop
resolve_done:
    mov rdi, r14
    mov esi, 0x1ed
    mov eax, 85
    syscall
    test rax, rax
    js fail
    mov r14, rax
    lea rsi, [rip + elf_template]
    lea rdi, [r15 + 0x3000]
    mov ecx, 120
    cld
    rep movsb
    mov eax, 120
    add eax, r12d
    add eax, ebx
    lea rdi, [r15 + 0x3000]
    mov dword ptr [rdi + 0x60], eax
    mov dword ptr [rdi + 0x64], 0
    mov dword ptr [rdi + 0x68], eax
    mov dword ptr [rdi + 0x6c], 0
    lea rsi, [r15 + 0x3000]
    mov edx, 120
    call write_all
    mov rsi, qword ptr [r15 + 0x3090]
    mov edx, r12d
    call write_all
    mov rsi, qword ptr [r15 + 0x3098]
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
    test ebp, ebp
    jnz fail
    cmp r12, qword ptr [r15 + 0x30a0]
    jae fail
    cmp r12, 0x7fffffff
    jae fail
    mov rdi, qword ptr [r15 + 0x3090]
    mov byte ptr [rdi + r12], al
    inc r12
    ret
emit_data_byte:
    cmp rbx, qword ptr [r15 + 0x30a0]
    jae fail
    mov rdi, qword ptr [r15 + 0x3098]
    mov byte ptr [rdi + rbx], al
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
