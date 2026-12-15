/* Linux SysV x86-64 only. No prologue: observe the entry stack pointer after
 * the return address has been pushed. For the fixed i64 signature (including
 * a stack argument), the observed low four bits must be eight. */
.text
.globl c_stack_low_bits
.type c_stack_low_bits, @function
c_stack_low_bits:
    movq %rsp, %rax
    andl $15, %eax
    ret
.size c_stack_low_bits, . - c_stack_low_bits
.section .note.GNU-stack,"",@progbits
