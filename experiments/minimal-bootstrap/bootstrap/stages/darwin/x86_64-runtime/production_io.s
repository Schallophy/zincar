# Ordinary Darwin Intel services for the production source bridge.
# Same private scalar calling convention as workspace.s.
.intel_syntax noprefix
.text
.macro darwin number
    mov eax,0x2000000+\number
    syscall
    jnc 99f
    neg rax
99:
.endm
.global read_file,write_file,open_file,close_file,map_rw,unmap_rw,exit_process,stat_file,create_file,unlink_file,entry_prepare,production_end
read_file:
    darwin 3
    ret
write_file:
    darwin 4
    ret
open_file:
    xor edx,edx
    darwin 5
    ret
close_file:
    darwin 6
    ret
map_rw:
.Lmap_rw:
    test rdi,rdi
    jle .Lmap_bad
    mov rsi,rdi
    xor edi,edi
    mov edx,3
    mov r10d,0x1002
    mov r8,-1
    xor r9d,r9d
    darwin 197
    ret
.Lmap_bad:
    mov rax,-22
    ret
unmap_rw:
    darwin 73
    ret
exit_process:
    darwin 1
    ud2
stat_file:
    push rsi
    sub rsp,160
    mov rsi,rsp
    darwin 338
    test rax,rax
    jne stat_done
    mov r8,[rsp+160]
    movzx edx,word ptr [rsp+4]
    mov [r8],rdx
    mov rdx,[rsp+96]
    mov [r8+8],rdx
    mov rdx,[rsp+48]
    mov [r8+16],rdx
    mov rdx,[rsp+56]
    mov [r8+24],rdx
stat_done:
    add rsp,168
    ret
create_file:
    mov edx,esi
    mov esi,0x601
    darwin 5
    ret
unlink_file:
    darwin 10
    ret

# LC_MAIN provides argc and argv in the ordinary process entry registers.
# The bridge uses a zeroed state block and a word-counted argv array.
# Allocate both from normal read/write mappings, with checked argc size.
entry_prepare:
    push rbp
    mov rbp,rsp
    sub rsp,32
    test edi,edi
    js entry_failure
    mov eax,edi
    mov [rbp-8],rax
    mov [rbp-16],rsi
    mov edi,65536
    call .Lmap_rw
    test rax,rax
    js entry_failure
    mov [rbp-24],rax
    mov rdi,[rbp-8]
    add rdi,2
    shl rdi,3
    call .Lmap_rw
    test rax,rax
    js entry_failure
    mov rcx,[rbp-8]
    mov [rax],rcx
    mov rsi,[rbp-16]
    lea rdi,[rax+8]
    cld
    rep movsq
    mov qword ptr [rdi],0
    mov rdx,rax
    mov rax,[rbp-24]
    leave
    ret
entry_failure:
    mov edi,1
    jmp exit_process
production_end:
