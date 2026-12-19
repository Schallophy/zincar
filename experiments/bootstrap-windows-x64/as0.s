.intel_syntax noprefix
.text
.include "pe.inc"
image:
  headers
entry:
  sub rsp,40
  call boot_read
  /* Build the complete image in memory; the native loader zeroes the
     workspace before entry. Do not write any prefix until validation. */
  push rsi
  lea rsi,[rip+pe_template]
  mov ecx,512
  rep movsb
  pop rsi
as_next:
  ptr r10,in_end
  cmp rsi,[r10]
  je as_done
  mov r13,rsi
find_eol:
  cmp r13,[r10]
  je trim_eol
  cmp byte ptr [r13],10
  je trim_eol
  inc r13
  jmp find_eol
trim_eol:
  mov r14,r13
trim_right:
  cmp r14,rsi
  je line_skip
  mov al,[r14-1]
  cmp al,32
  je trim_right_one
  cmp al,9
  je trim_right_one
  cmp al,13
  jne trim_left
trim_right_one:
  dec r14
  jmp trim_right
trim_left:
  cmp rsi,r14
  je line_skip
  mov al,[rsi]
  cmp al,32
  je trim_left_one
  cmp al,9
  jne line_ready
trim_left_one:
  inc rsi
  jmp trim_left
line_ready:
  cmp al,'#'
  je line_skip
  cmp byte ptr [r14-1],':'
  je as_label
  lea r15,[rip+instructions]
match_next:
  cmp byte ptr [r15],255
  je syntax_error
  movzx ecx,byte ptr [r15+2]
  mov rdx,r14
  sub rdx,rsi
  movzx ebx,byte ptr [r15+1]
  lea r11,[r15+rcx+3]
  cmp rcx,rdx
  ja match_reject
  xor eax,eax
match_char:
  cmp rax,rcx
  je match_found
  mov dl,[rsi+rax]
  cmp dl,[r15+rax+3]
  jne match_reject
  inc eax
  jmp match_char
match_reject:
  lea r15,[r11+rbx]
  jmp match_next
match_found:
  add rsi,rcx
  movzx r12d,byte ptr [r15]
  cmp r12d,4
  je as_import
  cmp r12d,5
  je as_ascii
  push rsi
  mov rsi,r11
  mov ecx,ebx
  rep movsb
  pop rsi
  test r12d,r12d
  jz require_end
  cmp r12d,1
  je as_decimal
  call read_name
  call reference_label
  cmp r12d,2
  jne require_end
  cmp rsi,r14
  jae syntax_error
  cmp byte ptr [rsi],']'
  jne syntax_error
  inc rsi
  jmp require_end
as_label:
  call read_name
  lea rdx,[rsi+1]
  cmp rdx,r14
  jne syntax_error
  cmp byte ptr [rsi],':'
  jne syntax_error
  mov r11,0x5f7374617274
  cmp rax,r11
  /* The full key is compared, not a name prefix. */
  jne label_regular
  ptr r10,output
  lea rdx,[r10+512]
  cmp rdi,rdx
  jne syntax_error
label_regular:
  call define_label
  inc rsi
  jmp require_end
as_decimal:
  xor r8d,r8d
  cmp rsi,r14
  jae syntax_error
  cmp byte ptr [rsi],'-'
  jne decimal_first
  inc rsi
  inc r8d
decimal_first:
  cmp rsi,r14
  jae syntax_error
  xor eax,eax
decimal_next:
  movzx edx,byte ptr [rsi]
  sub edx,'0'
  cmp edx,9
  ja syntax_error
  imul rax,rax,10
  add rax,rdx
  mov edx,2147483647
  add rdx,r8
  cmp rax,rdx
  ja syntax_error
  inc rsi
  cmp rsi,r14
  jb decimal_next
  test r8d,r8d
  jz decimal_emit
  neg eax
decimal_emit:
  stosd
  jmp require_end
as_import:
  cmp rsi,r14
  jne syntax_error
  mov ax,[r11]
  stosw
  mov eax,[r11+2]
  ptr r10,output
  sub rax,rdi
  add rax,r10
  sub eax,0xe00+4
  stosd
  jmp require_end
as_ascii:
  cmp rsi,r14
  jae syntax_error
  lodsb
  cmp al,'"'
  je require_end
  cmp al,92
  jne ascii_put
  cmp rsi,r14
  jae syntax_error
  lodsb
  cmp al,92
  je ascii_put
  cmp al,'"'
  je ascii_put
  cmp al,'n'
  je ascii_lf
  cmp al,'r'
  je ascii_cr
  cmp al,'t'
  je ascii_tab
  cmp al,'0'
  jne syntax_error
  xor eax,eax
  jmp ascii_put
ascii_lf:
  mov al,10
  jmp ascii_put
ascii_cr:
  mov al,13
  jmp ascii_put
ascii_tab:
  mov al,9
ascii_put:
  ptr r10,output
  add r10,0x1200
  cmp rdi,r10
  jae syntax_error
  stosb
  jmp as_ascii
require_end:
  cmp rsi,r14
  jne syntax_error
  ptr r10,output
  add r10,0x1200
  cmp rdi,r10
  ja syntax_error
line_skip:
  ptr r10,in_end
  mov rsi,r13
  cmp rsi,[r10]
  je as_done
  inc rsi
  jmp as_next
as_done:
  /* Entry must exist and the text must not be empty. */
  ptr r10,output
  lea rax,[r10+512]
  cmp rdi,rax
  je syntax_error
  ptr r10,nr_symbols
  mov rcx,[r10]
  ptr r10,symbols
  mov r11,0x5f7374617274
check_entry:
  test ecx,ecx
  jz syntax_error
  cmp [r10],r11
  je as_emit
  add r10,16
  dec ecx
  jmp check_entry
as_emit:
  call resolve_labels
  ptr rdi,output
  add rdi,0x1200
  lea rsi,[rip+import_template]
  mov ecx,512
  rep movsb
  call boot_write
  jmp boot_success

.include "fixup.inc"
.include "boot_io.inc"

instructions:
  .byte 0,0,22
  .ascii ".intel_syntax noprefix"
  .byte 0,0,5
  .ascii ".text"
  .byte 0,0,13
  .ascii ".globl _start"
  .byte 0,4,11
  .ascii "sub rsp, 56"
  .byte 72,131,236,56
  .byte 0,3,12
  .ascii "mov rcx, rax"
  .byte 72,137,193
  .byte 0,5,18
  .ascii "lea r9, [rsp + 40]"
  .byte 76,141,76,36,40
  .byte 0,9,27
  .ascii "mov qword ptr [rsp + 32], 0"
  .byte 72,199,68,36,32,0,0,0,0
  .byte 0,2,13
  .ascii "test eax, eax"
  .byte 133,192
  .byte 1,1,9
  .ascii "mov ecx, "
  .byte 185
  .byte 1,2,9
  .ascii "mov r8d, "
  .byte 65,184
  .byte 2,3,16
  .ascii "lea rdx, [rip + "
  .byte 72,141,21
  .byte 3,2,3
  .ascii "jz "
  .byte 15,132
  .byte 3,1,4
  .ascii "jmp "
  .byte 233
  .byte 4,6,35
  .ascii "call qword ptr [rip + GetStdHandle]"
  .byte 255,21,128,32,0,0
  .byte 4,6,32
  .ascii "call qword ptr [rip + WriteFile]"
  .byte 255,21,144,32,0,0
  .byte 4,6,34
  .ascii "call qword ptr [rip + ExitProcess]"
  .byte 255,21,152,32,0,0
  .byte 5,0,8
  .ascii ".ascii \""
  .byte 255
pe_template:
  headers
import_template:
  imports
.org 0x1200
imports
