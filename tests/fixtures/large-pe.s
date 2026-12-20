.import KERNEL32.dll ExitProcess
.text
_start:
  sub rsp, 40
  mov rax, .g0
  movzx rcx, byte [rax]
  callimp ExitProcess
  .zero 7000000
.data
.g0:
  .byte 42
