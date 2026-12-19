.intel_syntax noprefix
.text
.globl _start
_start:
  sub rsp, 56
  mov ecx, -11
  call qword ptr [rip + GetStdHandle]
  mov rcx, rax
  lea rdx, [rip + message]
  mov r8d, 15
  lea r9, [rsp + 40]
  mov qword ptr [rsp + 32], 0
  call qword ptr [rip + WriteFile]
  test eax, eax
  jz failed
  mov ecx, 42
  call qword ptr [rip + ExitProcess]
failed:
  mov ecx, 2
  call qword ptr [rip + ExitProcess]
message:
  .ascii "hello, win-x64\n"
