.intel_syntax noprefix
.text
.include "pe.inc"
image:
  headers
entry:
  sub rsp,40
  call boot_read
read_next:
  ptr r10,in_end
  cmp rsi,[r10]
  je decode_done
  lodsb
  cmp al,' '
  je read_next
  cmp al,9
  je read_next
  cmp al,10
  je read_next
  cmp al,13
  je read_next
  cmp al,'#'
  je comment
  call nibble
  shl eax,4
  mov ebx,eax
  ptr r10,in_end
  cmp rsi,[r10]
  je syntax_error
  lodsb
  call nibble
  or eax,ebx
  stosb
  jmp read_next
comment:
  ptr r10,in_end
  cmp rsi,[r10]
  je decode_done
  lodsb
  cmp al,10
  jne comment
  jmp read_next
decode_done:
  call boot_write
  jmp boot_success

.include "nibble.inc"
.include "boot_io.inc"
.org 0x1200
imports
