// Darwin arm64 fixed-arity, negative-errno syscall veneers. The variadic
// libc fcntl calling convention is deliberately not used.
#include <sys/syscall.h>
#ifndef __arm64__
#error "Darwin arm64 required"
#endif

.text
.p2align 2
.macro loop_trap symbol, number
    .globl \symbol
    .private_extern \symbol
\symbol:
    mov x16, #\number
    svc #0x80
    cneg x0, x0, cs
    ret
.endmacro
loop_trap _loop_socket, SYS_socket
loop_trap _loop_close, SYS_close_nocancel
#if defined(LOOP_PROBE_FLAGS_FAIL)
.globl _loop_fcntl
.private_extern _loop_fcntl
_loop_fcntl:
    mov x0, #-5
    ret
#else
loop_trap _loop_fcntl, SYS_fcntl_nocancel
#endif
loop_trap _loop_bind, SYS_bind
#if defined(LOOP_PROBE_TIMEOUT_TEST)
.globl _loop_connect
.private_extern _loop_connect
_loop_connect:
    mov x0, #-36
    ret
#else
loop_trap _loop_connect, SYS_connect_nocancel
#endif
loop_trap _loop_setopt, SYS_setsockopt
loop_trap _loop_getopt, SYS_getsockopt
#if defined(LOOP_PROBE_TIMEOUT_TEST)
.globl _loop_poll
.private_extern _loop_poll
_loop_poll:
    mov x0, #0
    mov x1, #0
    mov x16, #SYS_poll_nocancel
    svc #0x80
    b.cc 1f
    cmp x0, #4
    b.ne 0f
    adrp x9, _loop_test_eintr@PAGE
    ldr x10, [x9, _loop_test_eintr@PAGEOFF]
    add x10, x10, #1
    str x10, [x9, _loop_test_eintr@PAGEOFF]
0:
    neg x0, x0
1:
    ret

.data
.p2align 3
.globl _loop_test_eintr
_loop_test_eintr:
    .quad 0
#else
loop_trap _loop_poll, SYS_poll_nocancel
#endif
