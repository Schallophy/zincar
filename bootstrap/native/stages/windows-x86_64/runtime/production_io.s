# Auditable Win32 adapters for legacy raw scalar primitives used to rebuild
# the current compiler sources. Same private argument ABI as workspace.s.
# Internal addresses never rely on a fixed image base; r12 points to IAT.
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

.global raw_read,raw_write,raw_open,raw_close,raw_mem_alloc,raw_mem_free,raw_exit,raw_stat,raw_create,raw_unlink,raw_startup,production_end

raw_read:
    xor eax,eax
    jmp raw_io
raw_write:
    mov eax,1
raw_io:
    test rdi,rdi
    js badfd
    test rdx,rdx
    js invalid
    mov ecx,0xffffffff
    cmp rdx,rcx
    ja invalid
    frame 96
    mov [rsp+56],rax
    mov [rsp+64],rsi
    mov [rsp+72],rdx
    mov rcx,rdi
    cmp rcx,2
    ja io_handle
    mov eax,-10
    sub eax,ecx
    mov ecx,eax
    api 0
    mov rcx,rax
io_handle:
    test rcx,rcx
    jz io_badfd
    cmp rcx,-1
    je io_badfd
    mov rdx,[rsp+64]
    mov r8,[rsp+72]
    lea r9,[rsp+40]
    mov qword ptr [rsp+32],0
    mov dword ptr [rsp+40],0
    cmp qword ptr [rsp+56],0
    jne io_write
    api 8
    test eax,eax
    jnz io_count
    api 32
    cmp eax,109
    je io_eof
    cmp eax,38
    je io_eof
    call error_code
    jmp io_done
io_write:
    api 16
    test eax,eax
    jz io_error
io_count:
    mov eax,[rsp+40]
    cmp rax,[rsp+72]
    ja io_error
    jmp io_done
io_eof:
    xor eax,eax
    jmp io_done
io_badfd:
    mov rax,-9
    jmp io_done
io_error:
    mov rax,-5
io_done:
    unframe

badfd:
    mov rax,-9
    ret
invalid:
    mov rax,-22
    ret

# Normalize ordinary Win32 file errors to the established raw contract;
# the previous compiler treats other I/O failures as -5.
error_code:
    cmp eax,2
    je missing
    cmp eax,3
    je missing
    cmp eax,5
    je permission
    cmp eax,6
    je badfd
    cmp eax,80
    je exists
    cmp eax,183
    je exists
    cmp eax,87
    je invalid
    mov rax,-5
    ret
missing:
    mov rax,-2
    ret
permission:
    mov rax,-13
    ret
exists:
    mov rax,-17
    ret

raw_mem_alloc:
.Lmem_alloc:
    test rdi,rdi
    jle invalid
    frame 32
    xor ecx,ecx
    mov rdx,rdi
    mov r8d,12288
    mov r9d,4
    api 40
    test rax,rax
    jnz alloc_done
    mov rax,-12
alloc_done:
    unframe
raw_mem_free:
    test rdi,rdi
    jle invalid
    test rsi,rsi
    jle invalid
    frame 32
    mov rcx,rdi
    xor edx,edx
    mov r8d,32768
    api 48
    test eax,eax
    mov rax,-22
    jz free_done
    xor eax,eax
free_done:
    unframe
raw_close:
    test rdi,rdi
    js badfd
    cmp rdi,2
    jle close_std
    frame 32
    mov rcx,rdi
    api 64
    test eax,eax
    jnz close_ok
    api 32
    call error_code
    jmp close_done
close_ok:
    xor eax,eax
close_done:
    unframe
close_std:
    xor eax,eax
    ret
raw_exit:
    mov ecx,edi
    and rsp,-16
    sub rsp,32
    api 24
    int3

# Allocate just the required UTF-16 path storage; reject invalid input
# before an open/create/delete call. No fixed path buffer.
wide_path:
    test rdi,rdi
    jz invalid
    frame 80
    mov [rsp+56],rdi
    mov ecx,65001
    mov edx,8
    mov r8,rdi
    mov r9d,-1
    mov qword ptr [rsp+32],0
    mov qword ptr [rsp+40],0
    api 88
    test eax,eax
    jle path_bad
    mov [rsp+64],rax
    lea rdi,[rax+rax]
    call .Lmem_alloc
    test rax,rax
    js path_done
    mov [rsp+72],rax
    mov ecx,65001
    mov edx,8
    mov r8,[rsp+56]
    mov r9d,-1
    mov [rsp+32],rax
    mov rax,[rsp+64]
    mov [rsp+40],rax
    api 88
    test eax,eax
    jz path_free_bad
    cmp eax,[rsp+64]
    jne path_free_bad
    mov rax,[rsp+72]
    jmp path_done
path_free_bad:
    mov rcx,[rsp+72]
    xor edx,edx
    mov r8d,32768
    api 48
path_bad:
    mov rax,-22
path_done:
    unframe

raw_open:
    cmp rsi,2
    ja invalid
    xor eax,eax
    jmp open_common
raw_create:
    mov eax,1
open_common:
    frame 112
    mov [rsp+80],rax
    mov [rsp+88],rsi
    call wide_path
    test rax,rax
    js open_done
    mov [rsp+72],rax
    mov rcx,rax
    cmp qword ptr [rsp+80],0
    jne create_flags
    mov qword ptr [rsp+32],3
    mov edx,0x80000000
    cmp qword ptr [rsp+88],0
    je open_flags
    mov edx,0x40000000
    cmp qword ptr [rsp+88],1
    je open_flags
    mov edx,0xc0000000
    jmp open_flags
create_flags:
    mov qword ptr [rsp+32],2
    mov edx,0x40000000
open_flags:
    mov r8d,7
    xor r9d,r9d
    mov qword ptr [rsp+40],128
    mov qword ptr [rsp+48],0
    api 56
    cmp rax,-1
    jne open_cleanup
    api 32
    call error_code
open_cleanup:
    mov [rsp+96],rax
    mov rcx,[rsp+72]
    xor edx,edx
    mov r8d,32768
    api 48
    mov rax,[rsp+96]
open_done:
    unframe

raw_unlink:
    frame 80
    call wide_path
    test rax,rax
    js unlink_done
    mov [rsp+56],rax
    mov rcx,rax
    api 80
    test eax,eax
    jnz unlink_ok
    api 32
    call error_code
    jmp unlink_cleanup
unlink_ok:
    xor eax,eax
unlink_cleanup:
    mov [rsp+64],rax
    mov rcx,[rsp+56]
    xor edx,edx
    mov r8d,32768
    api 48
    mov rax,[rsp+64]
unlink_done:
    unframe

raw_stat:
    test rsi,rsi
    jz invalid
    frame 128
    mov [rsp+104],rsi
    call wide_path
    test rax,rax
    js stat_done
    mov [rsp+96],rax
    mov rcx,rax
    xor edx,edx
    lea r8,[rsp+48]
    api 72
    test eax,eax
    jz stat_error
    # Normalize the production compiler's four-word record. Last-write
    # FILETIME at offset 20 is in 100 ns ticks since 1601.
    mov rax,[rsp+68]
    test rax,rax
    js stat_range
    mov rcx,116444736000000000
    sub rax,rcx
    mov rcx,10000000
    cqo
    idiv rcx
    test rdx,rdx
    jns stat_time
    dec rax
    add rdx,rcx
stat_time:
    imul rdx,rdx,100
    mov r10,[rsp+104]
    mov [r10+16],rax
    mov [r10+24],rdx
    mov eax,33188
    test dword ptr [rsp+48],16
    jz stat_mode
    mov eax,16877
stat_mode:
    mov [r10],rax
    mov eax,[rsp+76]
    shl rax,32
    mov ecx,[rsp+80]
    or rax,rcx
    mov [r10+8],rax
    xor eax,eax
    jmp stat_cleanup
stat_range:
    mov rax,-22
    jmp stat_cleanup
stat_error:
    api 32
    call error_code
stat_cleanup:
    mov [rsp+112],rax
    mov rcx,[rsp+96]
    xor edx,edx
    mov r8d,32768
    api 48
    mov rax,[rsp+112]
stat_done:
    unframe

# Return a zero-filled compiler state in rax and an argc/argv block in
# rdx. The Win32 API supplies the quoted UTF-16 argv, then each individual
# string is measured and converted to UTF-8 without a fixed byte budget.
# Reserve argv and empty environment sentinels. The cold compiler has no
# environment dependency.
raw_startup:
    frame 160
    mov edi,65536
    call .Lmem_alloc
    test rax,rax
    js startup_error
    mov [rsp+64],rax
    api 104
    test rax,rax
    jz startup_error
    mov rcx,rax
    lea rdx,[rsp+72]
    mov dword ptr [rsp+72],0
    api 176
    test rax,rax
    jz startup_error
    mov [rsp+80],rax
    mov eax,[rsp+72]
    test eax,eax
    jle startup_error
    lea rax,[rax*8+24]
    mov [rsp+88],rax
    mov [rsp+96],rax
    mov qword ptr [rsp+104],0
startup_measure:
    mov rax,[rsp+104]
    cmp eax,[rsp+72]
    jae startup_allocate
    mov rcx,[rsp+80]
    mov r8,[rcx+rax*8]
    mov ecx,65001
    xor edx,edx
    mov r9d,-1
    mov qword ptr [rsp+32],0
    mov qword ptr [rsp+40],0
    mov qword ptr [rsp+48],0
    mov qword ptr [rsp+56],0
    api 96
    test eax,eax
    jle startup_error
    add [rsp+88],rax
    jc startup_error
    inc qword ptr [rsp+104]
    jmp startup_measure
startup_allocate:
    mov rdi,[rsp+88]
    call .Lmem_alloc
    test rax,rax
    js startup_error
    mov [rsp+112],rax
    mov ecx,[rsp+72]
    mov [rax],rcx
    add rax,[rsp+96]
    mov [rsp+120],rax
    mov rax,[rsp+88]
    sub rax,[rsp+96]
    mov [rsp+128],rax
    mov qword ptr [rsp+104],0
startup_convert:
    mov rax,[rsp+104]
    cmp eax,[rsp+72]
    jae startup_done
    mov rcx,[rsp+80]
    mov r8,[rcx+rax*8]
    mov ecx,65001
    xor edx,edx
    mov r9d,-1
    mov rax,[rsp+120]
    mov [rsp+32],rax
    mov rax,[rsp+128]
    cmp rax,2147483647
    ja startup_error
    mov [rsp+40],rax
    mov qword ptr [rsp+48],0
    mov qword ptr [rsp+56],0
    api 96
    test eax,eax
    jle startup_error
    mov rcx,[rsp+112]
    mov rdx,[rsp+104]
    mov r8,[rsp+120]
    mov [rcx+rdx*8+8],r8
    add [rsp+120],rax
    sub [rsp+128],rax
    jc startup_error
    inc qword ptr [rsp+104]
    jmp startup_convert
startup_done:
    mov rcx,[rsp+80]
    api 112
    mov rax,[rsp+64]
    mov rdx,[rsp+112]
    unframe
startup_error:
    mov ecx,1
    api 24
    int3
production_end:
