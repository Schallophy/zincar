/* All documentable Win64 calls are made with 32-byte shadow space and
   rsp aligned before CALL. We use Win32 pipes supplied by the caller. */
boot_read:
  sub rsp, 56
  mov ecx, -10
  mcall get_handle
  cmp rax, -1
  je io_error
  test rax, rax
  jz io_error
  ptr r10, in_handle
  mov [r10], rax
  ptr rsi, input
  mov r12d, 65537
read_chunk:
  ptr r10, in_handle
  mov rcx, [r10]
  mov rdx, rsi
  mov r8d, r12d
  lea r9, [rsp+40]
  mov qword ptr [rsp+32], 0
  mcall read_file
  test eax, eax
  jnz read_check
  /* Windows anonymous pipe EOF is ERROR_BROKEN_PIPE, while disk EOF is
     often successful zero bytes. GetLastError must be read immediately. */
  mcall (0x20a0-0xe00)
  cmp eax, 38
  je read_done
  cmp eax, 109
  je read_done
  jmp io_error
read_check:
  mov eax, [rsp+40]
  test eax,eax
  jz read_done
  add rsi,rax
  sub r12d,eax
  jnz read_chunk
  jmp syntax_error
read_done:
  ptr r10, in_end
  mov [r10],rsi
  ptr rsi,input
  ptr rdi,output
  add rsp,56
  ret

boot_write:
  sub rsp, 56
  mov ecx,-11
  mcall get_handle
  cmp rax,-1
  je io_error
  test rax,rax
  jz io_error
  ptr r10,out_handle
  mov [r10],rax
  ptr rsi,output
  mov r12,rdi
  sub r12,rsi
  jz write_done
write_chunk:
  ptr r10,out_handle
  mov rcx,[r10]
  mov rdx,rsi
  mov r8d,r12d
  lea r9,[rsp+40]
  mov qword ptr [rsp+32],0
  mcall write_file
  test eax,eax
  jz io_error
  mov eax,[rsp+40]
  test eax,eax
  jz io_error
  add rsi,rax
  sub r12,rax
  jnz write_chunk
write_done:
  add rsp,56
  ret

/* ExitProcess never returns; align from any internal error site. */
io_error:
  mov ecx,2
  jmp boot_exit
syntax_error:
  mov ecx,1
  jmp boot_exit
boot_success:
  xor ecx,ecx
boot_exit:
  and rsp,-16
  sub rsp,32
  mcall exit_proc
  int3
