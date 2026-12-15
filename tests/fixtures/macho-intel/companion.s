.intel_syntax noprefix
.text
.globl _macho_intel_step
_macho_intel_step:
    lea eax, [rdi + 7]
    ret
