.intel_syntax noprefix
.text
.globl _start
.extern elf_fixture_step
_start:
    mov edi, 30
    call elf_fixture_step
    mov r12d, eax
    mov eax, 1
    mov edi, 1
    movabs rsi, OFFSET fixture_message
    mov edx, 4
    syscall
    mov edi, r12d
    mov eax, 60
    syscall
.data
fixture_message:
    .byte 69, 76, 70, 10
