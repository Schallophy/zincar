exit_process:
    mov edi,ecx
    mov eax,0x2000001
    syscall
    ud2
