// Windows ARM64 process boundary. This deliberately uses only public Win32
// imports, with no CRT or target SDK linked into the executable.
.text
.macro win_call name
    adrp x16, __imp_\name
    ldr x16, [x16, :lo12:__imp_\name]
    blr x16
.endm

.macro enter name size=0
    .seh_proc \name
\name:
    stp x29, x30, [sp, #-16]!
    .seh_save_fplr_x 16
    mov x29, sp
    .seh_set_fp
    .if \size
        sub sp, sp, #\size
        .seh_stackalloc \size
    .endif
    .seh_endprologue
.endm

.macro leave
    .seh_startepilogue
    mov sp, x29
    .seh_set_fp
    ldp x29, x30, [sp], #16
    .seh_save_fplr_x 16
    ret
    .seh_nop

    .seh_endepilogue
    .seh_endproc
.endm

// Leaf stack probe. Probe 4 KiB intervals (Windows page/guard granularity),
// including the final address; SP and the integer parameter registers stay put.
zcr_stack_probe:
    sub x9, sp, x15, lsl #4
    mov x10, sp
.Lprobe:
    sub x10, x10, #4096
    cmp x10, x9
    b.ls .Lprobe_end
    ldr wzr, [x10]
    b .Lprobe
.Lprobe_end:
    ldr wzr, [x9]
    ret

.globl zcr_windows_start
enter zcr_windows_start, 16
    .ifdef ZCR_ARGS
        bl zcr_windows_args
        cbz x0, .Lstartup_error
        str x0, [sp]
        adrp x9, .g2147483647
        add x9, x9, :lo12:.g2147483647
        ldr x10, [x0]
        str x10, [x9]
        add x10, x0, #8
        str x10, [x9, #8]
    .elseif ZCR_MAIN_PARAMS >= 2
        bl zcr_windows_args
        cbz x0, .Lstartup_error
        str x0, [sp]
    .endif
    .if ZCR_MAIN_PARAMS >= 1
        mov x0, #0
        mov x1, #65536
        mov w2, #0x3000     // MEM_RESERVE | MEM_COMMIT
        mov w3, #4          // PAGE_READWRITE
        win_call VirtualAlloc
        cbz x0, .Lstartup_error
    .endif
    .if ZCR_MAIN_PARAMS >= 2
        ldr x1, [sp]
    .endif
    bl cfn_main
    win_call ExitProcess
.Lstartup_error:
    mov w0, #127
    win_call ExitProcess
    brk #0
leave

// Build the seed's [argc, argv[0], ..., argv[argc-1], NULL] layout.
// A process-lifetime block owns all UTF-8 args plus the slot table. Windows
// command lines are bounded at 32767 UTF-16 code units including the NUL;
// 128 KiB after the slots accommodates UTF-8 including per-argument NULs.
.ifdef ZCR_ARGS
.equ ZCR_NEEDS_ARGS, 1
.elseif ZCR_MAIN_PARAMS >= 2
.equ ZCR_NEEDS_ARGS, 1
.endif
.ifdef ZCR_NEEDS_ARGS
enter zcr_windows_args, 64
    win_call GetCommandLineW
    add x1, sp, #0
    win_call CommandLineToArgvW
    cbz x0, .Larg_failure
    str x0, [sp, #8]     // original UTF-16 pointer vector
    ldr w9, [sp]
    add x10, x9, #2
    lsl x10, x10, #3
    str x10, [sp, #40]   // slot table size
    mov x1, #131072
    add x1, x1, x10
    mov x0, #0
    mov w2, #0x3000
    mov w3, #4
    win_call VirtualAlloc
    cbz x0, .Larg_free_failure
    str x0, [sp, #16]   // argc/argv block
    ldr w9, [sp]
    str x9, [x0]
    ldr x10, [sp, #40]
    add x10, x0, x10
    str x10, [sp, #24]   // UTF-8 output cursor
    mov w10, #131072
    str w10, [sp, #48]   // UTF-8 capacity remaining
    str xzr, [sp, #32]   // argument index
.Larg_loop:
    ldr x9, [sp, #32]
    ldr w10, [sp]
    cmp x9, x10
    b.hs .Larg_done
    ldr x11, [sp, #8]
    ldr x2, [x11, x9, lsl #3]
    ldr x4, [sp, #24]
    ldr x11, [sp, #16]
    add x11, x11, #8
    str x4, [x11, x9, lsl #3]
    mov w0, #65001       // CP_UTF8
    mov w1, #0
    mov w3, #-1
    ldr w5, [sp, #48]
    mov x6, #0
    mov x7, #0
    win_call WideCharToMultiByte
    cbz w0, .Larg_free_failure
    ldr x9, [sp, #24]
    add x9, x9, w0, uxtw
    str x9, [sp, #24]
    ldr w10, [sp, #48]
    sub w10, w10, w0
    str w10, [sp, #48]
    ldr x9, [sp, #32]
    add x9, x9, #1
    str x9, [sp, #32]
    b .Larg_loop
.Larg_done:
    ldr x0, [sp, #8]
    win_call LocalFree
    ldr x0, [sp, #16]
    b .Larg_return
.Larg_free_failure:
    ldr x0, [sp, #8]
    win_call LocalFree
.Larg_failure:
    mov x0, #0
.Larg_return:
leave
.endif

zcr_windows_exit:
    // Leaf tail-call; retain the original caller's LR/SP for stack unwinding.
    adrp x16, __imp_ExitProcess
    ldr x16, [x16, :lo12:__imp_ExitProcess]
    br x16

// Convert GetLastError to a stable subset of the seed's negative errno ABI.
.macro win_errno
    win_call GetLastError
    cmp w0, #2           // FILE_NOT_FOUND
    b.eq 91f
    cmp w0, #3           // PATH_NOT_FOUND
    b.eq 91f
    cmp w0, #5           // ACCESS_DENIED
    b.eq 92f
    cmp w0, #6           // INVALID_HANDLE
    b.eq 93f
    cmp w0, #112         // DISK_FULL
    b.eq 94f
    cmp w0, #109         // BROKEN_PIPE
    b.eq 95f
    mov x0, #-5          // EIO
    b 96f
91: mov x0, #-2
    b 96f
92: mov x0, #-13
    b 96f
93: mov x0, #-9
    b 96f
94: mov x0, #-28
    b 96f
95: mov x0, #-32
96:
.endm

// Zincar handle namespace: 0/1/2 are inherited standard handles; other
// values returned by open() are native file handles. Kernel handles are
// aligned, so these values cannot collide.
.macro std_handle
    cmp x0, #2
    b.hi 90f
    neg w0, w0
    sub w0, w0, #10       // STD_INPUT_HANDLE, STD_OUTPUT_HANDLE, STD_ERROR_HANDLE
    win_call GetStdHandle
90:
.endm

.macro io name api is_read
enter zcr_windows_\name, 32
    // Win32 takes a DWORD size. Fall back to a short operation instead of
    // silently wrapping the low bits (usual restriction of read/write ABI).
    cbz x2, 89f
    cmp x2, #0
    b.lt 88f
    mov w9, #-1
    cmp x2, x9
    csel x2, x2, x9, lo
    str x1, [sp]
    str w2, [sp, #8]
    std_handle
    ldr x1, [sp]
    ldr w2, [sp, #8]
    add x3, sp, #12
    mov x4, #0
    win_call \api
    cbz w0, 87f
    ldr w0, [sp, #12]
    b 86f
87: win_errno
    .if \is_read
        cmn x0, #32       // pipe writer closed: EOF, not an I/O error
        b.ne 86f
    .else
        b 86f
    .endif
89: mov x0, #0
    b 86f
88: mov x0, #-22
86: leave
.endm

io read, ReadFile, 1
io write, WriteFile, 0

enter zcr_windows_close
    std_handle
    win_call CloseHandle
    cbnz w0, .Lclose_success
    win_errno
    b .Lclose_return
.Lclose_success:
    mov x0, #0
.Lclose_return:
leave

// Seed open() accepts only the three non-creating modes 0, 1 and 2.
zcr_windows_open:
    cmp x1, #2
    b.ls zcr_windows_open_mode
    mov x0, #-22
    ret

.ifdef ZCR_AOT
zcr_windows_create:
    mov x1, #3
    b zcr_windows_open_mode
zcr_windows_open_append:
    mov x1, #4
    b zcr_windows_open_mode

zcr_windows_stat:
    cbz x1, .Lstat_bad_buffer
    mov x2, x1
    mov x1, #5
    b zcr_windows_open_mode
.Lstat_bad_buffer:
    mov x0, #-14
    ret

zcr_windows_unlink:
    mov x1, #6
    b zcr_windows_open_mode

enter zcr_windows_mem_alloc
    cmp x0, #0
    b.le .Lalloc_invalid
    mov x1, x0
    mov x0, #0
    mov w2, #0x3000
    mov w3, #4
    win_call VirtualAlloc
    cbnz x0, .Lalloc_return
    mov x0, #-12
    b .Lalloc_return
.Lalloc_invalid:
    mov x0, #-22
.Lalloc_return:
leave

enter zcr_windows_mem_free
    cbz x0, .Lfree_invalid
    cmp x1, #0
    b.le .Lfree_invalid
    mov x1, #0
    mov w2, #0x8000
    win_call VirtualFree
    cbz w0, .Lfree_invalid
    mov x0, #0
    b .Lfree_return
.Lfree_invalid:
    mov x0, #-22
.Lfree_return:
leave

enter zcr_windows_sleep_ms
    sub x9, x0, #1
    mov x10, #60000
    cmp x9, x10
    b.hs .Lsleep_invalid
    win_call Sleep
    mov x0, #0
    b .Lsleep_return
.Lsleep_invalid:
    mov x0, #-22
.Lsleep_return:
leave
.endif

enter zcr_windows_open_mode, 96
    str w1, [sp, #0]
    str x0, [sp, #8]
    str x2, [sp, #40]     // stat destination (unused by ordinary opens)
    mov w0, #65001
    mov w1, #8            // MB_ERR_INVALID_CHARS
    ldr x2, [sp, #8]
    mov w3, #-1
    mov x4, #0
    mov w5, #0
    win_call MultiByteToWideChar
    cbz w0, .Lopen_errno
    str w0, [sp, #16]
    uxtw x1, w0
    lsl x1, x1, #1
    mov x0, #0
    mov w2, #0x3000
    mov w3, #4
    win_call VirtualAlloc
    cbz x0, .Lopen_nomem
    str x0, [sp, #24]
    mov x4, x0
    mov w0, #65001
    mov w1, #8
    ldr x2, [sp, #8]
    mov w3, #-1
    ldr w5, [sp, #16]
    win_call MultiByteToWideChar
    cbz w0, .Lopen_convert_error
    ldr w9, [sp]
    mov w4, #3            // OPEN_EXISTING
    .ifdef ZCR_AOT
        cmp w9, #3
        b.eq .Lopen_create
        cmp w9, #4
        b.eq .Lopen_append
        cmp w9, #5
        b.eq .Lstat_call
        cmp w9, #6
        b.eq .Lunlink_call
    .endif
    mov w1, #0x80000000   // GENERIC_READ
    cbz w9, .Lopen_call
    mov w1, #0x40000000   // GENERIC_WRITE
    cmp w9, #1
    b.eq .Lopen_call
    mov w1, #0xC0000000   // GENERIC_READ | GENERIC_WRITE
    b .Lopen_call
.ifdef ZCR_AOT
.Lopen_create:
    mov w1, #0x40000000   // GENERIC_WRITE
    mov w4, #2            // CREATE_ALWAYS (create or truncate)
    b .Lopen_call
.Lopen_append:
    mov w1, #4            // FILE_APPEND_DATA, deliberately no FILE_WRITE_DATA
    mov w4, #4            // OPEN_ALWAYS (create or append)
    b .Lopen_call
.Lstat_call:
    ldr x0, [sp, #24]
    mov w1, #0           // GetFileExInfoStandard
    add x2, sp, #48       // WIN32_FILE_ATTRIBUTE_DATA (36 bytes)
    win_call GetFileAttributesExW
    cbz w0, .Lopen_convert_error
    ldr x10, [sp, #40]
    ldr w9, [sp, #48]
    tst w9, #16
    mov x11, #33188       // regular file, synthetic 0644
    mov x12, #16877       // directory, synthetic 0755
    csel x11, x11, x12, eq
    ldp w9, w12, [sp, #76]
    orr x9, x12, x9, lsl #32
    stp x11, x9, [x10]
    ldr w9, [sp, #68]    // last-write FILETIME low word
    ldr w12, [sp, #72]
    orr x9, x9, x12, lsl #32
    movz x11, #0x8000
    movk x11, #0xd53e, lsl #16
    movk x11, #0xb1de, lsl #32
    movk x11, #0x019d, lsl #48
    sub x9, x9, x11       // from Windows to Unix epoch (100 ns units)
    movz x11, #0x9680
    movk x11, #0x98, lsl #16
    sdiv x12, x9, x11
    msub x9, x12, x11, x9
    cmp x9, #0
    b.ge .Lstat_store_time
    sub x12, x12, #1
    add x9, x9, x11
.Lstat_store_time:
    mov x11, #100
    mul x9, x9, x11
    stp x12, x9, [x10, #16]
    mov x0, #0
    b .Lopen_free
.Lunlink_call:
    ldr x0, [sp, #24]
    win_call DeleteFileW
    cbz w0, .Lopen_convert_error
    mov x0, #0
    b .Lopen_free
.endif
.Lopen_call:
    ldr x0, [sp, #24]
    mov w2, #7
    mov x3, #0
    mov w5, #0x80
    mov x6, #0
    win_call CreateFileW
    cmn x0, #1
    b.ne .Lopen_free
.Lopen_convert_error:
    win_errno
.Lopen_free:
    str x0, [sp, #32]
    ldr x0, [sp, #24]
    mov x1, #0
    mov w2, #0x8000       // MEM_RELEASE
    win_call VirtualFree
    ldr x0, [sp, #32]
    b .Lopen_return
.Lopen_errno:
    win_errno
    b .Lopen_return
.Lopen_nomem:
    mov x0, #-12
.Lopen_return:
leave
