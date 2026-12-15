.intel_syntax noprefix
.text
.globl elf_fixture_step
elf_fixture_step:
    mov eax, edi
    add eax, 7
    ret
