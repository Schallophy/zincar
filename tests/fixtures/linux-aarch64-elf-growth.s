.text
_start:
  adrp x9, .s0
  add x9, x9, :lo12:.s0
  ldrb w0, [x9]
  adrp x10, .g0
  add x10, x10, :lo12:.g0
  ldrb w10, [x10]
  sub x0, x10, x0
  add x0, x0, #41
  mov x8, #93
  svc #0
; @text-padding@
.data
.s0:
  .ascii "@readonly-padding@"
.g0:
  .ascii "@writable-padding@"
