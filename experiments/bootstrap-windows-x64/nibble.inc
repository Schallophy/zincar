/* AL -> EAX; ASCII only, error is fail-closed. */
nibble:
  movzx eax,al
  cmp eax,'0'
  jb syntax_error
  cmp eax,'9'
  ja nibble_letter
  sub eax,'0'
  ret
nibble_letter:
  or eax,32
  cmp eax,'a'
  jb syntax_error
  cmp eax,'f'
  ja syntax_error
  sub eax,'a'-10
  ret
