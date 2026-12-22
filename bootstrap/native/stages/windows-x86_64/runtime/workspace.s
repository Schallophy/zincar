# Audit listing for the checked scalar workspace adapters on Windows x64.
# r12: PE import address table; r13/r14/r15: workspace base/used/capacity.
# Internal helpers use the same private scalar ABI as on Linux. Only
# imported calls use the Windows x64 ABI; reserve shadow space/alignment.
.intel_syntax noprefix
.text
.macro api slot
    call qword ptr [r12+\slot]
.endm
.macro frame bytes
    push rbp
    mov rbp,rsp
    and rsp,-16
    sub rsp,\bytes
.endm
.macro unframe
    mov rsp,rbp
    pop rbp
    ret
.endm
.global read_byte,write_byte,write_word,append_byte,append_word,buffer_size,flush_buffer,buffer_at,buffer_set,flush_range,workspace_end
read_byte:
    frame 64
    mov ecx,-10
    api 0
    test rax,rax
    jz read_error
    cmp rax,-1
    je read_error
    mov rcx,rax
    lea rdx,[rsp+48]
    mov r8d,1
    lea r9,[rsp+40]
    mov qword ptr [rsp+32],0
    api 8
    test eax,eax
    jnz read_ok
    api 32
    cmp eax,109
    je read_eof
    cmp eax,38
    je read_eof
read_error:
    mov rax,-2
    jmp read_done
read_ok:
    cmp dword ptr [rsp+40],0
    je read_eof
    cmp dword ptr [rsp+40],1
    jne read_error
    movzx eax,byte ptr [rsp+48]
    jmp read_done
read_eof:
    mov rax,-1
read_done:
    unframe

write_byte:
    cmp rdi,255
    ja workspace_bad
    mov edx,1
    jmp write_scalar
write_word:
    mov edx,8
write_scalar:
    push rdi
    mov rsi,rsp
    call write_range
    add rsp,8
    ret

append_byte:
    cmp rdi,255
    ja workspace_bad
    mov edx,1
    jmp append_scalar
append_word:
    mov edx,8
append_scalar:
    # Avoid crossing a guard page via a large stack decrement. All growth
    # uses ordinary read/write maps. The Win32 allocation has no exec bit.
    frame 80
    mov [rsp+40],rdi
    mov [rsp+48],rdx
    mov rax,r15
    sub rax,r14
    cmp rax,rdx
    jae append_store
    mov rdx,r15
    test rdx,rdx
    jnz append_grow
    mov edx,4096
    jmp append_allocate
append_grow:
    add rdx,rdx
    js append_fail
append_allocate:
    mov [rsp+56],rdx
    xor ecx,ecx
    mov r8d,12288
    mov r9d,4
    api 40
    test rax,rax
    jz append_fail
    mov [rsp+64],rax
    test r13,r13
    jz append_publish
    mov rdi,rax
    mov rsi,r13
    mov rcx,r14
    cld
    rep movsb
    mov rcx,r13
    xor edx,edx
    mov r8d,32768
    api 48
    test eax,eax
    jnz append_publish
    # Failure preserves the old buffer and releases the unused replacement.
    mov rcx,[rsp+64]
    xor edx,edx
    mov r8d,32768
    api 48
    jmp append_fail
append_publish:
    mov r13,[rsp+64]
    mov r15,[rsp+56]
append_store:
    mov rax,[rsp+40]
    mov rcx,[rsp+48]
    cmp rcx,1
    je append_one
    mov [r13+r14],rax
    add r14,8
    jmp append_ok
append_one:
    mov [r13+r14],al
    inc r14
append_ok:
    xor eax,eax
    unframe
append_fail:
    mov rax,-2
    unframe

buffer_size:
    mov rax,r14
    ret
flush_buffer:
    mov rsi,r13
    mov rdx,r14
    jmp write_range
buffer_at:
    cmp rdi,r14
    jae workspace_bad
    movzx eax,byte ptr [r13+rdi]
    ret
buffer_set:
    cmp rdi,r14
    jae workspace_bad
    cmp rsi,255
    ja workspace_bad
    mov [r13+rdi],sil
    xor eax,eax
    ret
flush_range:
    cmp rdi,r14
    ja workspace_bad
    mov rax,r14
    sub rax,rdi
    cmp rsi,rax
    ja workspace_bad
    mov rdx,rsi
    lea rsi,[r13+rdi]
    jmp write_range
workspace_bad:
    mov rax,-2
    ret

write_range:
    test rdx,rdx
    jz write_range_empty
    frame 80
    mov [rsp+64],rsi
    mov [rsp+72],rdx
    mov ecx,-11
    api 0
    test rax,rax
    jz write_range_error
    cmp rax,-1
    je write_range_error
    mov [rsp+56],rax
write_range_loop:
    mov rcx,[rsp+56]
    mov rdx,[rsp+64]
    mov r8,[rsp+72]
    mov eax,65536
    cmp r8,rax
    cmova r8,rax
    lea r9,[rsp+40]
    mov qword ptr [rsp+32],0
    api 16
    test eax,eax
    jz write_range_error
    mov eax,[rsp+40]
    test eax,eax
    jz write_range_error
    cmp rax,[rsp+72]
    ja write_range_error
    add [rsp+64],rax
    sub [rsp+72],rax
    jnz write_range_loop
    xor eax,eax
    unframe
write_range_error:
    mov rax,-2
    unframe
write_range_empty:
    xor eax,eax
    ret
workspace_end:
