# Auditable Darwin Intel x86-64 checked bootstrap_io workspace.
# The scalar private ABI and r13/r14/r15 workspace registers are shared
# with the Linux and Windows x86 frontends. Only OS services differ.
.intel_syntax noprefix
.text
.macro darwin number
    mov eax,0x2000000+\number
    syscall
    jnc 99f
    neg rax
99:
.endm
.global read_byte,write_byte,write_word,append_byte,append_word,buffer_size,flush_buffer,buffer_at,buffer_set,flush_range,workspace_end
read_byte:
    sub rsp,8
read_loop:
    xor edi,edi
    mov rsi,rsp
    mov edx,1
    darwin 3
    cmp rax,-4
    je read_loop
    cmp rax,1
    je read_value
    test rax,rax
    jz read_eof
    mov rax,-2
    jmp read_done
read_eof:
    mov rax,-1
    jmp read_done
read_value:
    movzx eax,byte ptr [rsp]
read_done:
    add rsp,8
    ret

write_byte:
    cmp rdi,255
    ja buffer_bad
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
    ja buffer_bad
    mov edx,1
    jmp append
append_word:
    mov edx,8
append:
    push rbp
    mov rbp,rsp
    sub rsp,32
    mov [rbp-8],rdi
    mov [rbp-16],rdx
    mov rax,r15
    sub rax,r14
    cmp rax,rdx
    jae append_store
    mov rsi,r15
    test rsi,rsi
    jnz append_grow
    mov esi,4096
    jmp append_map
append_grow:
    add rsi,rsi
    js append_error
append_map:
    mov [rbp-24],rsi
    xor edi,edi
    mov edx,3
    mov r10d,0x1002
    mov r8,-1
    xor r9d,r9d
    darwin 197
    test rax,rax
    js append_error
    mov [rbp-32],rax
    test r13,r13
    jz append_publish
    mov rdi,rax
    mov rsi,r13
    mov rcx,r14
    cld
    rep movsb
    mov rdi,r13
    mov rsi,r15
    darwin 73
    test rax,rax
    jz append_publish
    mov rdi,[rbp-32]
    mov rsi,[rbp-24]
    darwin 73
    jmp append_error
append_publish:
    mov r13,[rbp-32]
    mov r15,[rbp-24]
append_store:
    mov rax,[rbp-8]
    mov rcx,[rbp-16]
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
    leave
    ret
append_error:
    mov rax,-2
    leave
    ret
buffer_size:
    mov rax,r14
    ret
flush_buffer:
    mov rsi,r13
    mov rdx,r14
    jmp write_range
buffer_at:
    cmp rdi,r14
    jae buffer_bad
    movzx eax,byte ptr [r13+rdi]
    ret
buffer_set:
    cmp rdi,r14
    jae buffer_bad
    cmp rsi,255
    ja buffer_bad
    mov [r13+rdi],sil
    xor eax,eax
    ret
flush_range:
    cmp rdi,r14
    ja buffer_bad
    mov rax,r14
    sub rax,rdi
    cmp rsi,rax
    ja buffer_bad
    mov rdx,rsi
    lea rsi,[r13+rdi]
    jmp write_range
buffer_bad:
    mov rax,-2
    ret

write_range:
    test rdx,rdx
    jz write_done
write_loop:
    mov edi,1
    # Darwin writes the second syscall result to rdx. Preserve length.
    push rdx
    darwin 4
    pop rdx
    cmp rax,-4
    je write_loop
    test rax,rax
    jle buffer_bad
    cmp rax,rdx
    ja buffer_bad
    add rsi,rax
    sub rdx,rax
    jnz write_loop
write_done:
    xor eax,eax
    ret
workspace_end:
