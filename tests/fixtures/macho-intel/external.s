.intel_syntax noprefix
.text
.globl _start
_start:
    and rsp, -16
    mov edi, 30
    call _macho_intel_step
    mov r12d, eax
    mov eax, 0x2000004
    mov edi, 1
    lea rsi, [rip + L_message]
    mov edx, 4
    syscall
    mov eax, 0x2000001
    mov edi, r12d
    syscall
.data
L_message:
    .ascii "x86\n"
