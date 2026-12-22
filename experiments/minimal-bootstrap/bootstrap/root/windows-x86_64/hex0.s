# Native Windows x86-64 hexadecimal root. Non-normative audit listing
# assembled together with the shared Windows workspace reference.
# Input/output are ordinary redirected byte streams. No output is
# published until every token has validated and the buffer is complete.
.intel_syntax noprefix
.text
    lea r12,[rip-3879]             # IAT 0x10e0; text starts at 0x2000
    xor r13d,r13d
    xor r14d,r14d
    xor r15d,r15d
    mov ebx,-1                     # -1 = no pending high nibble
    xor ebp,ebp                    # line comment flag
next_byte:
    call read_byte
    cmp rax,-1
    je decode_done
    test rax,rax
    js io_error
    test ebp,ebp
    jz not_comment
    cmp al,10
    jne next_byte
    xor ebp,ebp
    jmp next_byte
not_comment:
    cmp al,'#'
    jne whitespace
    mov ebp,1
    jmp next_byte
whitespace:
    cmp al,32
    je next_byte
    cmp al,9
    je next_byte
    cmp al,10
    je next_byte
    cmp al,13
    je next_byte
    cmp al,'0'
    jb syntax_error
    cmp al,'9'
    ja hex_letter
    sub al,'0'
    jmp digit
hex_letter:
    or al,32
    cmp al,'a'
    jb syntax_error
    cmp al,'f'
    ja syntax_error
    sub al,'a'-10
digit:
    movzx eax,al
    test ebx,ebx
    jns paired
    mov ebx,eax
    jmp next_byte
paired:
    shl ebx,4
    or eax,ebx
    mov edi,eax
    mov ebx,-1
    call append_byte
    test rax,rax
    js io_error
    jmp next_byte
decode_done:
    test ebx,ebx
    jns syntax_error
    call flush_buffer
    test rax,rax
    js io_error
    xor ecx,ecx
    jmp exit_process
syntax_error:
    mov ecx,1
    jmp exit_process
io_error:
    mov ecx,2
exit_process:
    and rsp,-16
    sub rsp,32
    call qword ptr [r12+24]
    int3
