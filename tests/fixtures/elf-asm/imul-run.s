.text
_start:
    mov r8, 3
    imul r10, r8, -2147483648
    mov r11, -6442450944
    cmp r10, r11
    jne fail
    imul rax, r8, 2147483647
    mov rcx, 6442450941
    cmp rax, rcx
    jne fail
    imul r9, r8, 127
    cmp r9, 381
    jne fail
    imul rax, r8, -128
    cmp rax, -384
    jne fail
    mov edi, 42
    jmp done
fail:
    mov edi, 1
done:
    mov eax, 60
    syscall
