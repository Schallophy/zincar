/* Input identifiers: 1..8 ASCII letters, digits, underscores. The exact
   bytes form the key; no folded spelling or probabilistic hash. */
read_name:
  xor eax,eax
  xor ecx,ecx
name_next:
  ptr r10,in_end
  cmp rsi,[r10]
  je name_done
  movzx edx,byte ptr [rsi]
  cmp dl,'_'
  je name_add
  cmp dl,'0'
  jb name_done
  cmp dl,'9'
  jbe name_add
  mov r8d,edx
  or r8d,32
  cmp r8d,'a'
  jb name_done
  cmp r8d,'z'
  ja name_done
name_add:
  inc ecx
  cmp ecx,8
  ja syntax_error
  shl rax,8
  or rax,rdx
  inc rsi
  jmp name_next
name_done:
  test ecx,ecx
  jz syntax_error
  ret

/* RAX key, RDI current output cursor. */
define_label:
  ptr r10,nr_symbols
  mov rcx,[r10]
  cmp ecx,32
  jae syntax_error
  ptr r10,symbols
define_search:
  test ecx,ecx
  jz define_new
  cmp [r10],rax
  je syntax_error
  add r10,16
  dec ecx
  jmp define_search
define_new:
  mov [r10],rax
  mov [r10+8],rdi
  ptr r10,nr_symbols
  inc qword ptr [r10]
  ret

/* Reserve four bytes, store the reference's source cursor and key. */
reference_label:
  ptr r10,nr_fixups
  mov rcx,[r10]
  cmp ecx,32
  jae syntax_error
  inc qword ptr [r10]
  shl ecx,4
  ptr r10,fixups
  mov [r10+rcx],rax
  mov [r10+rcx+8],rdi
  add rdi,4
  ret

resolve_labels:
  ptr r10,nr_fixups
  mov r9,[r10]
  ptr r10,fixups
resolve_next:
  test r9d,r9d
  jz resolve_done
  mov rax,[r10]
  mov r8,[r10+8]
  ptr r10,nr_symbols
  mov rcx,[r10]
  ptr r10,symbols
resolve_search:
  test ecx,ecx
  jz syntax_error
  cmp [r10],rax
  je resolve_one
  add r10,16
  dec ecx
  jmp resolve_search
resolve_one:
  mov rdx,[r10+8]
  sub rdx,r8
  sub rdx,4
  mov [r8],edx
  ptr r10,nr_fixups
  mov rcx,[r10]
  sub rcx,r9
  inc ecx
  shl ecx,4
  ptr r10,fixups
  add r10,rcx
  dec r9d
  jmp resolve_next
resolve_done:
  ret
