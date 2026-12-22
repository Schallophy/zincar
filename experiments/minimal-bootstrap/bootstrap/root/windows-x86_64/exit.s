exit_process:
    and rsp,-16
    sub rsp,32
    call qword ptr [r12+24]
    int3
