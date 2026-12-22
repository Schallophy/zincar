# Shared Linux private bootstrap workspace; independent development listing.
# The long branches preserve the original checked source-derived layout.
.intel_syntax noprefix
.text
native_read:
.byte 72, 131, 236, 8                # sub rsp, 8
native_retry:
xor eax, eax
xor edi, edi
.byte 72, 137, 230                        # mov rsi, rsp
mov edx, 1
syscall
.byte 72, 131, 248, 252              # cmp rax, -4
  .byte 15, 132
  .long native_retry - . - 4
.byte 72, 131, 248, 1                # cmp rax, 1
  .byte 15, 132
  .long native_value - . - 4
.byte 72, 133, 192                        # test rax, rax
mov eax, 4294967294
  .byte 15, 133
  .long native_done - . - 4
mov eax, 4294967295
  .byte 233
  .long native_done - . - 4
native_value:
.byte 15, 182, 4, 36                 # movzx eax, byte ptr [rsp]
native_done:
.byte 72, 152                                  # cdqe
.byte 72, 131, 196, 8                # add rsp, 8
ret
native_read_end:
# Write one byte to stdout; -2 on invalid input or write failure.
# A process with a closed pipe retains normal SIGPIPE behavior.
native_write:
.byte 72, 129, 255, 255, 0, 0, 0 # cmp rdi, 255
.byte 15, 151, 192                        # seta al
.byte 132, 192                                 # test al, al
  .byte 15, 133
  .long write_bad - . - 4
.byte 87                                            # push rdi
write_retry:
mov eax, 1
mov edi, 1
.byte 72, 137, 230                        # mov rsi, rsp
mov edx, 1
syscall
.byte 72, 131, 248, 252              # cmp rax, -4
  .byte 15, 132
  .long write_retry - . - 4
.byte 72, 131, 196, 8                # add rsp, 8
.byte 72, 131, 248, 1                # cmp rax, 1
  .byte 15, 133
  .long write_bad - . - 4
xor eax, eax
ret
write_bad:
.byte 72, 199, 192, 254, 255, 255, 255 # mov rax, -2
ret
n_write_end:
# Write the little-endian representation of a scalar; honor partial writes.
native_word:
.byte 87                                            # push rdi
.byte 72, 137, 230                        # mov rsi, rsp
mov edx, 8
word_retry:
mov eax, 1
mov edi, 1
syscall
.byte 72, 131, 248, 252              # cmp rax, -4
  .byte 15, 132
  .long word_retry - . - 4
.byte 72, 133, 192                        # test rax, rax
  .byte 15, 132
  .long word_bad - . - 4
.byte 15, 152, 193                        # sets cl
.byte 132, 201                                 # test cl, cl
  .byte 15, 133
  .long word_bad - . - 4
.byte 72, 1, 198                          # add rsi, rax
.byte 72, 41, 194                         # sub rdx, rax
  .byte 15, 133
  .long word_retry - . - 4
.byte 72, 131, 196, 8                # add rsp, 8
xor eax, eax
ret
word_bad:
.byte 72, 131, 196, 8                # add rsp, 8
.byte 72, 199, 192, 254, 255, 255, 255 # mov rax, -2
ret
native_word_end:
# One process-local growable byte buffer. Its private pointer, length and
# capacity live in reserved r13/r14/r15 in program code. No addresses are
# exposed to source code. Startup zeroes all three, then jumps to main.
buf_byte:
.byte 72, 129, 255, 255, 0, 0, 0 # cmp rdi, 255
.byte 15, 151, 192                        # seta al
.byte 132, 192                                 # test al, al
  .byte 15, 133
  .long buffer_bad - . - 4
mov edx, 1
  .byte 233
  .long buf_append - . - 4
buf_word:
mov edx, 8
buf_append:
.byte 87                                            # push rdi
.byte 82                                            # push rdx
.byte 76, 137, 248                        # mov rax, r15
.byte 76, 41, 240                         # sub rax, r14
.byte 72, 57, 208                         # cmp rax, rdx
.byte 15, 147, 192                        # setae al
.byte 132, 192                                 # test al, al
  .byte 15, 133
  .long buf_store - . - 4
.byte 77, 133, 255                        # test r15, r15
  .byte 15, 133
  .long buf_grow - . - 4
mov eax, 9
xor edi, edi
mov esi, 4096
mov edx, 3
.byte 65, 186, 34, 0, 0, 0 # mov r10d, 34
.byte 73, 199, 192, 255, 255, 255, 255 # mov r8, -1
.byte 69, 49, 201                         # xor r9d, r9d
syscall
.byte 72, 133, 192                        # test rax, rax
.byte 15, 152, 193                        # sets cl
.byte 132, 201                                 # test cl, cl
  .byte 15, 133
  .long buf_error - . - 4
.byte 73, 137, 197                        # mov r13, rax
.byte 65, 191, 0, 16, 0, 0 # mov r15d, 4096
  .byte 233
  .long buf_store - . - 4
buf_grow:
.byte 75, 141, 20, 63                # lea rdx, [r15+r15]
.byte 72, 133, 210                        # test rdx, rdx
.byte 15, 152, 193                        # sets cl
.byte 132, 201                                 # test cl, cl
  .byte 15, 133
  .long buf_error - . - 4
.byte 76, 137, 239                        # mov rdi, r13
.byte 76, 137, 254                        # mov rsi, r15
.byte 65, 186, 1, 0, 0, 0  # mov r10d, 1
mov eax, 25
syscall
.byte 72, 133, 192                        # test rax, rax
.byte 15, 152, 193                        # sets cl
.byte 132, 201                                 # test cl, cl
  .byte 15, 133
  .long buf_error - . - 4
.byte 73, 137, 197                        # mov r13, rax
.byte 73, 137, 215                        # mov r15, rdx
buf_store:
.byte 89                                            # pop rcx
.byte 88                                            # pop rax
.byte 72, 131, 249, 1                # cmp rcx, 1
  .byte 15, 132
  .long buf_one - . - 4
.byte 75, 137, 68, 53, 0        # mov qword ptr [r13+r14], rax
.byte 73, 131, 198, 8                # add r14, 8
xor eax, eax
ret
buf_one:
.byte 67, 136, 68, 53, 0        # mov byte ptr [r13+r14], al
.byte 73, 255, 198                        # inc r14
xor eax, eax
ret
buf_error:
.byte 72, 131, 196, 16               # add rsp, 16
buffer_bad:
.byte 72, 199, 192, 254, 255, 255, 255 # mov rax, -2
ret
buf_size:
.byte 76, 137, 240                        # mov rax, r14
ret
buf_at:
.byte 76, 57, 247                         # cmp rdi, r14
.byte 15, 147, 192                        # setae al
.byte 132, 192                                 # test al, al
  .byte 15, 133
  .long buffer_bad - . - 4
.byte 65, 15, 182, 68, 61, 0 # movzx eax, byte ptr [r13+rdi]
ret
buf_set:
.byte 76, 57, 247                         # cmp rdi, r14
.byte 15, 147, 192                        # setae al
.byte 132, 192                                 # test al, al
  .byte 15, 133
  .long buffer_bad - . - 4
.byte 72, 129, 254, 255, 0, 0, 0 # cmp rsi, 255
.byte 15, 151, 192                        # seta al
.byte 132, 192                                 # test al, al
  .byte 15, 133
  .long buffer_bad - . - 4
.byte 65, 136, 116, 61, 0       # mov byte ptr [r13+rdi], sil
xor eax, eax
ret
buf_range:
.byte 76, 57, 247                         # cmp rdi, r14
.byte 15, 151, 192                        # seta al
.byte 132, 192                                 # test al, al
  .byte 15, 133
  .long buffer_bad - . - 4
.byte 76, 137, 240                        # mov rax, r14
.byte 72, 41, 248                         # sub rax, rdi
.byte 72, 57, 198                         # cmp rsi, rax
.byte 15, 151, 192                        # seta al
.byte 132, 192                                 # test al, al
  .byte 15, 133
  .long buffer_bad - . - 4
.byte 72, 137, 242                        # mov rdx, rsi
.byte 73, 141, 116, 61, 0       # lea rsi, [r13+rdi]
  .byte 233
  .long buf_write - . - 4
buf_flush:
.byte 76, 137, 238                        # mov rsi, r13
.byte 76, 137, 242                        # mov rdx, r14
buf_write:
.byte 72, 133, 210                        # test rdx, rdx
  .byte 15, 132
  .long buf_done - . - 4
buf_wr:
mov eax, 1
mov edi, 1
syscall
.byte 72, 131, 248, 252              # cmp rax, -4
  .byte 15, 132
  .long buf_wr - . - 4
.byte 72, 133, 192                        # test rax, rax
  .byte 15, 132
  .long buffer_bad - . - 4
.byte 15, 152, 193                        # sets cl
.byte 132, 201                                 # test cl, cl
  .byte 15, 133
  .long buffer_bad - . - 4
.byte 72, 1, 198                          # add rsi, rax
.byte 72, 41, 194                         # sub rdx, rax
  .byte 15, 133
  .long buf_wr - . - 4
buf_done:
xor eax, eax
ret
buf_end:
