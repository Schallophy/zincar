/* tools/native_driver_host.c — platform host for the standalone native driver.
 *
 * The C host links one C-ABI object compiled from tools/native_driver.zcr
 * (the live compiler, assembler and embedded stdlib providers). It delegates
 * explicit AOT `build` and `check` commands to the existing native driver core
 * and implements single-file `run` without Python, a checkout, Clang, helper
 * executables, cache files or temporary files:
 *
 *   Linux x86-64: compile to ELF assembly in memory, assemble in memory, seal
 *   the ELF in an anonymous memfd and exec it in a child by descriptor.
 *   macOS arm64: compile to Mach-O assembly in memory, assemble in memory, map
 *   the freestanding image in a child with MAP_JIT, commit the pages RX and
 *   enter the script's _start with its argv.
 *
 * Intel macOS supports standalone AOT build/check/fmt, retaining the separate
 * installed script runner. Windows x64 uses tools/native_driver_host_windows.c.
 * Other hosts fail at build time; see docs/native-distribution-plan.md.
 */
#if defined(__linux__) && !defined(_GNU_SOURCE)
#define _GNU_SOURCE
#endif
#if defined(__APPLE__) && !defined(_DARWIN_C_SOURCE)
#define _DARWIN_C_SOURCE
#endif

#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/stat.h>
#include <sys/types.h>
#include <sys/file.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#if defined(__linux__) && defined(__x86_64__)
#define ND_LINUX 1
#define ND_TARGET_STR "--target=linux-x86_64"
#define ND_EMIT_STR "--emit=elf-asm"
#define ND_HOST_TARGET "linux-x86_64"
#define ND_MAP_ANON MAP_ANONYMOUS
#include <sys/syscall.h>
#elif defined(__APPLE__) && (defined(__arm64__) || defined(__aarch64__) || defined(__x86_64__))
#define ND_MACOS 1
#if defined(__x86_64__)
#define ND_MACOS_INTEL 1
#define ND_TARGET_STR "--target=macos-x86_64"
#define ND_HOST_TARGET "macos-x86_64"
#else
#define ND_TARGET_STR "--target=macos-aarch64"
#define ND_HOST_TARGET "macos-aarch64"
#endif
#define ND_EMIT_STR "--emit=asm"
#define ND_MAP_ANON MAP_ANON
#include <libkern/OSCacheControl.h>
#include <mach-o/dyld.h>
#include <mach-o/loader.h>
#include <pthread.h>
#else
#error "tools/native_driver_host.c supports Linux x86-64 and macOS; see docs/native-distribution-plan.md for other targets"
#endif

static void nd_reset_child_signals(void) {
    signal(SIGINT, SIG_DFL);
    signal(SIGHUP, SIG_DFL);
    signal(SIGPIPE, SIG_DFL);
    signal(SIGTERM, SIG_DFL);
#ifdef SIGXFZ
    signal(SIGXFZ, SIG_DFL);
#endif
#ifdef SIGXFSZ
    signal(SIGXFSZ, SIG_DFL);
#endif
}

/* The linked Zincar C-ABI object. */
extern int64_t zc_drive(int64_t sp, int64_t target, int64_t emit);
extern int64_t zc_fmt_main(int64_t sp, int64_t unused1, int64_t unused2);
extern int64_t zc_compiler_main(int64_t h, int64_t sp, int64_t unused);
extern int64_t zc_assembler_main(int64_t h, int64_t sp, int64_t unused);
extern char **environ;

/* Compiler and assembler run in child main threads on a large private stack;
 * the compiler's lowering arena alone is 64 MiB and its worst-case recursive
 * frames need the same budget the source bootstrap uses. */
#define ND_STACK_MIB 1024U

extern int64_t nd_call_on_stack(void *top, int64_t (*fn)(int64_t, int64_t, int64_t),
                                int64_t a, int64_t b, int64_t c);

#if defined(ND_LINUX) || defined(ND_MACOS_INTEL)
__asm__(
    ".text\n"
#ifdef ND_MACOS_INTEL
    ".globl _nd_call_on_stack\n"
    "_nd_call_on_stack:\n"
#else
    ".globl nd_call_on_stack\n"
    ".type nd_call_on_stack,@function\n"
    "nd_call_on_stack:\n"
#endif
    "  push %rbp\n"
    "  mov %rsp, %rbp\n"
    "  mov %rdi, %rsp\n"
    "  mov %rsi, %rax\n"
    "  mov %rdx, %rdi\n"
    "  mov %rcx, %rsi\n"
    "  mov %r8, %rdx\n"
    "  call *%rax\n"
    "  mov %rbp, %rsp\n"
    "  pop %rbp\n"
    "  ret\n"
#ifdef ND_LINUX
    ".size nd_call_on_stack,.-nd_call_on_stack\n"
    ".section .note.GNU-stack,\"\",@progbits\n"
#endif
);
#else
__asm__(
    ".text\n"
    ".p2align 2\n"
    ".globl _nd_call_on_stack\n"
    "_nd_call_on_stack:\n"
    "  stp x29, x30, [sp, #-16]!\n"
    "  mov x29, sp\n"
    "  mov x9, x1\n"
    "  mov sp, x0\n"
    "  mov x0, x2\n"
    "  mov x1, x3\n"
    "  mov x2, x4\n"
    "  blr x9\n"
    "  mov sp, x29\n"
    "  ldp x29, x30, [sp], #16\n"
    "  ret\n");
#endif

#ifndef ND_BUILD_VERSION
#define ND_BUILD_VERSION "development"
#endif

/* ---------------------------------------------------------------- diagnostics */

static void nd_eprintf(const char *fmt, ...) {
    va_list ap;
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fflush(stderr);
}

static int nd_bad(const char *fmt, ...) {
    va_list ap;
    fputs("zincar: ", stderr);
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
    fflush(stderr);
    return 2;
}

static int nd_fail(const char *fmt, ...) {
    va_list ap;
    fputs("zincar: ", stderr);
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
    fflush(stderr);
    return 1;
}

static int nd_usage(int success) {
    FILE *out = success ? stdout : stderr;
    fprintf(out, "usage: zincar build FILE [-o OUT] [" ND_TARGET_STR "] [--no-opt] [--safe|--raw]\n");
    fprintf(out, "       zincar check FILE [" ND_TARGET_STR "] [--safe|--raw] [--no-opt]\n");
    fprintf(out, "       zincar emit-c-abi FILE [--target=TARGET] [--backend=native|llvm] [--safe|--raw] [--no-opt] [--c-entry]\n");
    fprintf(out, "       zincar fmt [--check|--write] [PATH...]\n");
#ifndef ND_MACOS_INTEL
    fprintf(out, "       zincar run FILE [" ND_TARGET_STR "] [--no-opt] [--safe|--raw] [--stack=NMiB|compiler] -- [args...]\n");
#endif
    fprintf(out, "       zincar --version\n");
    fprintf(out, "       --module-source PATH        register an explicit local module source\n");
    fprintf(out, "       --stack=NMiB|compiler|auto   native stack reserve\n");
    fprintf(out, "       --stack-guard                bound user program stack use\n");
    fprintf(out, "       --stdlib-root=PATH           debug: use filesystem stdlib instead of embedded std\n");
    fflush(out);
    return success ? 0 : 2;
}

/* ---------------------------------------------------------------- large stacks */

static void *nd_map_stack_exact(size_t *total_out) {
    /* Keep the mapping chosen by nd_map_stack and its size coupled: try the
     * largest mapping first and only succeed once; both callers use the same
     * requested size when mmap succeeds. */
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) { page = 4096; }
    size_t guard = (size_t)page;
    int flags = MAP_PRIVATE | ND_MAP_ANON;
#ifdef MAP_NORESERVE
    flags |= MAP_NORESERVE;
#endif
    for (unsigned mib = ND_STACK_MIB; mib >= 128U; mib /= 2U) {
        size_t total = (size_t)mib * 1024U * 1024U + guard;
        void *p = mmap(NULL, total, PROT_READ | PROT_WRITE, flags, -1, 0);
        if (p == MAP_FAILED) { continue; }
        if (mprotect(p, guard, PROT_NONE) != 0) {
            munmap(p, total);
            continue;
        }
        *total_out = total;
        return p;
    }
    return NULL;
}

static int64_t nd_call_three(int64_t (*fn)(int64_t, int64_t, int64_t),
                             int64_t a, int64_t b, int64_t c, int *ok) {
    size_t total = 0;
    void *stack = nd_map_stack_exact(&total);
    if (stack == NULL) { *ok = 0; return 0; }
    uintptr_t top = (uintptr_t)((unsigned char *)stack + total) & ~(uintptr_t)15;
    int64_t rc = nd_call_on_stack((void *)top, fn, a, b, c);
    munmap(stack, total);
    *ok = 1;
    return rc;
}

/* ---------------------------------------------------------------- child calls */

/* Build the startup block shape zcr_argc/zcr_argv expect. */
static uint64_t *nd_startup_block(int argc, char **argv) {
    uint64_t *sp = (uint64_t *)calloc((size_t)argc + 4U, sizeof(uint64_t));
    if (sp == NULL) { return NULL; }
    sp[0] = (uint64_t)argc;
    for (int i = 0; i < argc; ++i) {
        sp[1 + i] = (uint64_t)(uintptr_t)argv[i];
    }
    sp[argc + 1] = 0;
    sp[argc + 2] = 0;
    return sp;
}

static void nd_child_call(int64_t (*fn)(int64_t, int64_t, int64_t),
                          int argc, char **argv, int need_header) {
    uint64_t *sp = nd_startup_block(argc, argv);
    if (sp == NULL) { _exit(125); }
    int64_t h = 0;
    if (need_header) {
        void *block = calloc(1, 65536U);
        if (block == NULL) { _exit(125); }
        h = (int64_t)(uintptr_t)block;
    }
    size_t total = 0;
    void *stack = nd_map_stack_exact(&total);
    if (stack == NULL) { _exit(125); }
    uintptr_t top = (uintptr_t)((unsigned char *)stack + total) & ~(uintptr_t)15;
    int64_t rc = nd_call_on_stack((void *)top, fn, h, (int64_t)(uintptr_t)sp, 0);
    _exit((int)(rc & 255));
}

static volatile sig_atomic_t nd_signal = 0;
static volatile pid_t nd_child = 0;

static void nd_signal_handler(int sig) {
    nd_signal = sig;
    pid_t pid = nd_child;
    if (pid > 0) {
        (void)kill(pid, sig);
    }
}

static int64_t nd_now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) { return 0; }
    return (int64_t)ts.tv_sec * 1000 + (int64_t)(ts.tv_nsec / 1000000);
}

/* Wait for a child while forwarding SIGINT/SIGTERM/SIGHUP. Returns the shell
 * style status (128+signal for a signalled child). */
static int nd_wait_child(pid_t pid, int report_signal) {
    struct sigaction sa, old_int, old_term, old_hup;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = nd_signal_handler;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    sigaction(SIGINT, &sa, &old_int);
    sigaction(SIGTERM, &sa, &old_term);
    sigaction(SIGHUP, &sa, &old_hup);
    int pending_signal = nd_signal;
    nd_signal = 0;
    nd_child = pid;
    nd_signal = pending_signal;

    int status = 0;
    int64_t deadline = 0;
    int failed = 0;
    for (;;) {
        int flags = nd_signal ? WNOHANG : 0;
        pid_t w = waitpid(pid, &status, flags);
        if (w == pid) { break; }
        if (w == 0) {
            if (deadline == 0) {
                if (nd_signal != 0) { (void)kill(pid, (int)nd_signal); }
                deadline = nd_now_ms() + 5000;
            }
            if (nd_now_ms() >= deadline) {
                (void)kill(pid, SIGKILL);
            }
            struct timespec ts = {0, 20 * 1000 * 1000};
            (void)nanosleep(&ts, NULL);
            continue;
        }
        if (errno == EINTR) { continue; }
        failed = 1;
        break;
    }
    nd_child = 0;
    nd_signal = 0;
    sigaction(SIGINT, &old_int, NULL);
    sigaction(SIGTERM, &old_term, NULL);
    sigaction(SIGHUP, &old_hup, NULL);
    if (failed) { return 120; }
    if (WIFEXITED(status)) { return WEXITSTATUS(status); }
    if (WIFSIGNALED(status)) {
        int sig = WTERMSIG(status);
        if (report_signal && sig != SIGINT) {
            nd_eprintf("zincar: JIT script terminated by signal %d\n", sig);
        }
        return 128 + sig;
    }
    return 120;
}

/* Forward SIGINT/SIGTERM/SIGHUP to the active child. nd_wait_child installs
 * the handlers before waiting, but installing them just before forking the
 * script removes the tiny window in which a console Ctrl-C could otherwise
 * take the driver process before its child exists. */
static void nd_arm_signal_handlers(void) {
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = nd_signal_handler;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    (void)sigaction(SIGINT, &sa, NULL);
    (void)sigaction(SIGTERM, &sa, NULL);
    (void)sigaction(SIGHUP, &sa, NULL);
    nd_signal = 0;
    nd_child = 0;
}

/* ---------------------------------------------------------------- byte buffers */

typedef struct {
    unsigned char *data;
    size_t len;
    size_t cap;
} nd_buf;

static int nd_buf_append(nd_buf *b, const unsigned char *p, size_t n) {
    if (n == 0) { return 0; }
    if (b->len > SIZE_MAX - n) { return -1; }
    size_t need = b->len + n;
    if (need > b->cap) {
        size_t cap = b->cap ? b->cap : 65536U;
        while (cap < need) {
            if (cap > SIZE_MAX / 2U) { return -1; }
            cap *= 2U;
        }
        unsigned char *grown = (unsigned char *)realloc(b->data, cap);
        if (grown == NULL) { return -1; }
        b->data = grown;
        b->cap = cap;
    }
    memcpy(b->data + b->len, p, n);
    b->len = need;
    return 0;
}

static int nd_read_all(int fd, nd_buf *b) {
    unsigned char tmp[65536];
    for (;;) {
        ssize_t n = read(fd, tmp, sizeof(tmp));
        if (n == 0) { return 0; }
        if (n < 0) {
            if (errno == EINTR) { continue; }
            return -1;
        }
        if (nd_buf_append(b, tmp, (size_t)n) != 0) { return -1; }
    }
}

static int nd_write_all(int fd, const unsigned char *p, size_t n) {
    size_t done = 0;
    while (done < n) {
        ssize_t w = write(fd, p + done, n - done);
        if (w < 0) {
            if (errno == EINTR) { continue; }
            return -1;
        }
        if (w == 0) { return -1; }
        done += (size_t)w;
    }
    return 0;
}

/* ---------------------------------------------------------------- tool children */

static int nd_capture_tool(int64_t (*fn)(int64_t, int64_t, int64_t),
                           int argc, char **argv, nd_buf *out) {
    int fds[2];
    if (pipe(fds) != 0) { return nd_fail("cannot create compiler pipe: %s", strerror(errno)); }
    pid_t pid = fork();
    if (pid < 0) {
        int e = errno;
        close(fds[0]);
        close(fds[1]);
        return nd_fail("cannot fork compiler: %s", strerror(e));
    }
    if (pid == 0) {
        close(fds[0]);
        if (dup2(fds[1], 1) < 0) { _exit(125); }
        if (fds[1] != 1) { close(fds[1]); }
        nd_child_call(fn, argc, argv, 1);
        _exit(125);
    }
    close(fds[1]);
    int rr = nd_read_all(fds[0], out);
    close(fds[0]);
    int code = nd_wait_child(pid, 0);
    if (code != 0) { return code; }
    if (rr != 0) { return nd_fail("cannot read compiler output: %s", strerror(errno)); }
    return 0;
}

static int nd_run_assembler(const unsigned char *asm_data, size_t asm_len,
                            const char *target, nd_buf *img) {
    int in[2], out[2];
    if (pipe(in) != 0) { return nd_fail("cannot create assembler input pipe: %s", strerror(errno)); }
    if (pipe(out) != 0) {
        close(in[0]); close(in[1]);
        return nd_fail("cannot create assembler output pipe: %s", strerror(errno));
    }
    pid_t writer = fork();
    if (writer < 0) {
        int e = errno;
        close(in[0]); close(in[1]); close(out[0]); close(out[1]);
        return nd_fail("cannot fork assembler writer: %s", strerror(e));
    }
    if (writer == 0) {
        close(in[0]);
        close(out[0]);
        close(out[1]);
        signal(SIGPIPE, SIG_IGN);
        int ok = nd_write_all(in[1], asm_data, asm_len) == 0;
        close(in[1]);
        _exit(ok ? 0 : 121);
    }
    close(in[1]);
    pid_t assembler = fork();
    if (assembler < 0) {
        int e = errno;
        close(in[0]); close(out[0]); close(out[1]);
        nd_wait_child(writer, 0);
        return nd_fail("cannot fork assembler: %s", strerror(e));
    }
    if (assembler == 0) {
        close(out[0]);
        if (dup2(in[0], 0) < 0) { _exit(125); }
        if (dup2(out[1], 1) < 0) { _exit(125); }
        if (in[0] != 0) { close(in[0]); }
        if (out[1] != 1) { close(out[1]); }
        char *argv[4];
        argv[0] = (char *)"zincar-as";
        argv[1] = (char *)"--stdin";
        argv[2] = (char *)target;
        argv[3] = NULL;
        nd_child_call(zc_assembler_main, 3, argv, 1);
        _exit(125);
    }
    close(in[0]);
    close(out[1]);
    int rr = nd_read_all(out[0], img);
    close(out[0]);
    int acode = nd_wait_child(assembler, 0);
    int wcode = nd_wait_child(writer, 0);
    if (acode != 0) { return acode; }
    if (rr != 0 || wcode != 0) {
        return nd_fail("assembler process failed: %s", strerror(errno));
    }
    return 0;
}

/* Intel macOS uses this host for AOT build/check/fmt only. Its installed JIT
 * remains on the existing separate runner pending standalone run acceptance. */
#ifndef ND_MACOS_INTEL
/* ---------------------------------------------------------------- image execution */

static char *nd_getcwd(void) {
    size_t cap = 4096;
    while (cap <= (1U << 20)) {
        char *buf = (char *)malloc(cap);
        if (buf == NULL) { return NULL; }
        if (getcwd(buf, cap) != NULL) { return buf; }
        int e = errno;
        free(buf);
        if (e != ERANGE) { return NULL; }
        cap *= 2U;
    }
    return NULL;
}

#ifdef ND_LINUX

#ifndef MFD_CLOEXEC
#define MFD_CLOEXEC 0x0001U
#endif
#ifndef MFD_ALLOW_SEALING
#define MFD_ALLOW_SEALING 0x0002U
#endif
#ifndef MFD_EXEC
#define MFD_EXEC 0x0010U
#endif
#ifndef F_ADD_SEALS
#define F_ADD_SEALS 1033
#endif
#ifndef IMMUTABLE_SEALS
#define IMMUTABLE_SEALS 0x000FU
#endif
#ifndef AT_EMPTY_PATH
#define AT_EMPTY_PATH 0x1000
#endif

static uint16_t nd_u16(const unsigned char *p) {
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static uint32_t nd_u32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t nd_u64(const unsigned char *p) {
    uint64_t v = 0;
    for (int i = 7; i >= 0; --i) { v = (v << 8) | p[i]; }
    return v;
}

static int nd_check_elf(const unsigned char *img, size_t len) {
    if (len < 64) { return -1; }
    if (img[0] != 0x7f || img[1] != 'E' || img[2] != 'L' || img[3] != 'F' ||
        img[4] != 2 || img[5] != 1 || img[6] != 1) { return -1; }
    if (nd_u16(img + 16) != 2 || nd_u16(img + 18) != 62) { return -1; }
    uint64_t entry = nd_u64(img + 24);
    uint64_t phoff = nd_u64(img + 32);
    uint16_t phent = nd_u16(img + 54);
    uint16_t phnum = nd_u16(img + 56);
    if (phent != 56 || phnum < 1 || phnum > 16) { return -1; }
    if (phoff > len || (uint64_t)phnum * phent > len - phoff) { return -1; }
    int code = 0;
    for (uint16_t i = 0; i < phnum; ++i) {
        const unsigned char *ph = img + phoff + (uint64_t)i * phent;
        uint32_t kind = nd_u32(ph);
        uint32_t flags = nd_u32(ph + 4);
        uint64_t vaddr = nd_u64(ph + 16);
        uint64_t memsz = nd_u64(ph + 40);
        if ((kind == 1 && (flags & 3U) == 3U) || kind == 3 ||
            (kind == 0x6474e551U && (flags & 1U) != 0)) {
            return -1;
        }
        if (kind == 1 && (flags & 1U) != 0 && vaddr <= entry && entry - vaddr < memsz) {
            code = 1;
        }
    }
    return code ? 0 : -1;
}

static int nd_exec_image(const unsigned char *img, size_t len,
                         char **script_argv, int script_argc) {
    (void)script_argc;
    if (nd_check_elf(img, len) != 0) {
        return nd_fail("cannot prepare an anonymous JIT image (invalid C ABI image)");
    }
    long fd = syscall(SYS_memfd_create, "zincar-jit", MFD_CLOEXEC | MFD_ALLOW_SEALING | MFD_EXEC);
    if (fd < 0 && errno == EINVAL) {
        fd = syscall(SYS_memfd_create, "zincar-jit", MFD_CLOEXEC | MFD_ALLOW_SEALING);
    }
    if (fd < 0) {
        return nd_fail("cannot prepare an anonymous JIT image (%s); use zincar build and execute the artifact",
                       strerror(errno));
    }
    if (nd_write_all((int)fd, img, len) != 0) {
        int e = errno;
        close((int)fd);
        return nd_fail("cannot write the anonymous JIT image (%s); use zincar build and execute the artifact",
                       strerror(e));
    }
    if (fcntl((int)fd, F_ADD_SEALS, IMMUTABLE_SEALS) != 0) {
        int e = errno;
        close((int)fd);
        return nd_fail("cannot seal the anonymous JIT image (%s); use zincar build and execute the artifact",
                       strerror(e));
    }
    nd_arm_signal_handlers();
    pid_t pid = fork();
    if (pid < 0) {
        int e = errno;
        close((int)fd);
        return nd_fail("cannot fork script: %s", strerror(e));
    }
    if (pid == 0) {
        struct rlimit core = {0, 0};
        (void)setrlimit(RLIMIT_CORE, &core);
        nd_reset_child_signals();
        (void)syscall(SYS_execveat, (int)fd, "", script_argv, environ, AT_EMPTY_PATH);
        if (errno == ENOSYS) {
            char path[64];
            snprintf(path, sizeof(path), "/proc/self/fd/%ld", fd);
            execve(path, script_argv, environ);
        }
        int e = errno;
        nd_eprintf("zincar: cannot execute the anonymous JIT image (%s); use zincar build and execute the artifact\n",
                   strerror(e));
        _exit(1);
    }
    close((int)fd);
    return nd_wait_child(pid, 1);
}

#else

typedef struct {
    uint64_t text_size;
    uint64_t data_size;
    uint64_t data_filesize;
    uint64_t entryoff;
} nd_macho_image;

static uint32_t nd_le32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t nd_le64(const unsigned char *p) {
    uint64_t v = 0;
    for (int i = 7; i >= 0; --i) { v = (v << 8) | p[i]; }
    return v;
}

static int nd_parse_macho(const unsigned char *img, size_t len, nd_macho_image *out) {
    long page = sysconf(_SC_PAGESIZE);
    if (page != 16384) { return -1; }
    if (len < 32 || nd_le32(img) != 0xfeedfacfU || nd_le32(img + 4) != 0x0100000cU ||
        nd_le32(img + 12) != 2U) {
        return -1;
    }
    uint32_t ncmds = nd_le32(img + 16);
    uint32_t sizeofcmds = nd_le32(img + 20);
    if (sizeofcmds > len - 32 || ncmds == 0 || ncmds > 64) { return -1; }
    size_t end = 32U + (size_t)sizeofcmds;
    size_t pos = 32U;
    int have_text = 0;
    int have_data = 0;
    int have_main = 0;
    uint64_t text_vmaddr = 0;
    uint64_t data_vmaddr = 0;
    uint64_t text_size = 0;
    uint64_t data_size = 0;
    uint64_t data_filesize = 0;
    uint64_t data_fileoff = 0;
    uint64_t entryoff = 0;
    for (uint32_t i = 0; i < ncmds; ++i) {
        if (pos + 8 > end) { return -1; }
        uint32_t cmd = nd_le32(img + pos);
        uint32_t cmdsize = nd_le32(img + pos + 4);
        if (cmdsize < 8 || cmdsize > end - pos) { return -1; }
        if (cmd == LC_SEGMENT_64 && cmdsize >= 72) {
            const unsigned char *seg = img + pos + 8;
            uint64_t vmaddr = nd_le64(img + pos + 24);
            uint64_t vmsize = nd_le64(img + pos + 32);
            uint64_t fileoff = nd_le64(img + pos + 40);
            uint64_t filesize = nd_le64(img + pos + 48);
            uint32_t initprot = nd_le32(img + pos + 60);
            if (strncmp((const char *)seg, "__TEXT", 16) == 0) {
                if (have_text || fileoff != 0 || filesize == 0 || filesize != vmsize ||
                    filesize > len || filesize % (uint64_t)page != 0 || filesize <= end ||
                    (initprot & 5U) != 5U) {
                    return -1;
                }
                have_text = 1;
                text_vmaddr = vmaddr;
                text_size = filesize;
            } else if (strncmp((const char *)seg, "__DATA", 16) == 0) {
                if (have_data || vmsize > len || vmsize % (uint64_t)page != 0 ||
                    filesize > vmsize || (filesize != 0 && filesize != vmsize)) {
                    return -1;
                }
                have_data = 1;
                data_vmaddr = vmaddr;
                data_size = vmsize;
                data_filesize = filesize;
                data_fileoff = fileoff;
            }
        } else if (cmd == LC_MAIN && cmdsize >= 24) {
            if (have_main) { return -1; }
            have_main = 1;
            entryoff = nd_le64(img + pos + 8);
        }
        pos += cmdsize;
    }
    if (!have_text || !have_main || entryoff < 32U || entryoff >= text_size) { return -1; }
    if (have_data) {
        if (data_fileoff != text_size || data_vmaddr != text_vmaddr + text_size ||
            data_filesize > len - (size_t)text_size) {
            return -1;
        }
    } else {
        data_size = 0;
        data_filesize = 0;
    }
    out->text_size = text_size;
    out->data_size = data_size;
    out->data_filesize = data_filesize;
    out->entryoff = entryoff;
    return 0;
}

static int nd_exec_image(const unsigned char *img, size_t len,
                         char **script_argv, int script_argc) {
    nd_macho_image info;
    if (nd_parse_macho(img, len, &info) != 0) {
        return nd_fail("cannot prepare an anonymous JIT image (invalid Mach-O executable image)");
    }
    nd_arm_signal_handlers();
    pid_t pid = fork();
    if (pid < 0) { return nd_fail("cannot fork script: %s", strerror(errno)); }
    if (pid == 0) {
        struct rlimit core = {0, 0};
        (void)setrlimit(RLIMIT_CORE, &core);
        nd_reset_child_signals();
        size_t span = (size_t)(info.text_size + info.data_size);
        void *text = NULL;
        /* XNU rejects MAP_JIT combined with MAP_FIXED. Reserve the contiguous
         * span, release its text part and remap MAP_JIT at that exact hint.
         * The remaining reservation becomes the non-JIT writable data page. */
        for (int attempt = 0; attempt < 4 && text == NULL; ++attempt) {
            void *reserve = mmap(NULL, span, PROT_NONE, MAP_PRIVATE | ND_MAP_ANON, -1, 0);
            if (reserve == MAP_FAILED) { break; }
            if (munmap(reserve, (size_t)info.text_size) != 0) {
                (void)munmap((unsigned char *)reserve + info.text_size,
                             (size_t)info.data_size);
                break;
            }
            void *mapped = mmap(reserve, (size_t)info.text_size, PROT_READ | PROT_WRITE,
                                MAP_PRIVATE | ND_MAP_ANON | MAP_JIT, -1, 0);
            if (mapped == reserve) { text = reserve; break; }
            if (mapped != MAP_FAILED) { (void)munmap(mapped, (size_t)info.text_size); }
            if (info.data_size > 0) {
                (void)munmap((unsigned char *)reserve + info.text_size,
                             (size_t)info.data_size);
            }
        }
        if (text == NULL) {
            nd_eprintf("zincar: cannot prepare an anonymous JIT image (mmap MAP_JIT failed: %s); use zincar build and execute the artifact\n",
                       strerror(errno));
            _exit(1);
        }
        if (info.data_size > 0) {
            if (mprotect((unsigned char *)text + info.text_size, (size_t)info.data_size,
                         PROT_READ | PROT_WRITE) != 0) {
                nd_eprintf("zincar: cannot prepare an anonymous JIT image (data mprotect failed: %s); use zincar build and execute the artifact\n",
                           strerror(errno));
                _exit(1);
            }
        }
        pthread_jit_write_protect_np(0);
        memcpy(text, img, (size_t)info.text_size);
        if (info.data_filesize > 0) {
            memcpy((unsigned char *)text + info.text_size, img + info.text_size,
                   (size_t)info.data_filesize);
        }
        pthread_jit_write_protect_np(1);
        if (mprotect(text, (size_t)info.text_size, PROT_READ | PROT_EXEC) != 0) {
            nd_eprintf("zincar: cannot prepare an anonymous JIT image (mprotect RX failed: %s); use zincar build and execute the artifact\n",
                       strerror(errno));
            _exit(1);
        }
        sys_icache_invalidate(text, (size_t)info.text_size);

        size_t envc = 0;
        while (environ != NULL && environ[envc] != NULL) { ++envc; }
        size_t words = (size_t)script_argc + 3U + envc;
        uintptr_t *block = (uintptr_t *)calloc(words, sizeof(uintptr_t));
        if (block == NULL) { _exit(125); }
        block[0] = (uintptr_t)script_argc;
        for (int i = 0; i < script_argc; ++i) {
            block[1 + i] = (uintptr_t)script_argv[i];
        }
        block[script_argc + 1] = 0;
        for (size_t i = 0; i < envc; ++i) {
            block[(size_t)script_argc + 2U + i] = (uintptr_t)environ[i];
        }
        block[(size_t)script_argc + 2U + envc] = 0;
        int64_t (*entry)(int64_t, char **) =
            (int64_t (*)(int64_t, char **))(void *)((unsigned char *)text + info.entryoff);
        (void)entry((int64_t)script_argc, (char **)&block[1]);
        _exit(0);
    }
    return nd_wait_child(pid, 1);
}

#endif

/* ---------------------------------------------------------------- run cache */

/* Explicit `run --cache` stores one validated executable image per content key.
 * The cache is never consulted or written without the flag; every hit checks
 * the running toolchain digest, the compiler's consumed-source receipt and the
 * cached image digest before the image is handed to the normal executor. */

#define ND_CACHE_MAGIC "ZCRUN001"
#define ND_CACHE_FORMAT 1U
#define ND_CACHE_HEADER 96U
#define ND_CACHE_PATH_MAX 4096U
#define ND_CACHE_MAX_IMAGE (512U * 1024U * 1024U)
#define ND_CACHE_MAX_RECEIPT (40U + 64U * (1024U + 32U))
#define ND_RECEIPT_HEADER 40U
#define ND_RECEIPT_PATH 1024U
#define ND_RECEIPT_DIGEST 32U
#define ND_RECEIPT_RECORD (ND_RECEIPT_PATH + ND_RECEIPT_DIGEST)
#define ND_RECEIPT_MAX_FILES 64U

typedef struct {
    uint32_t h[8];
    uint64_t total;
    unsigned char buf[64];
    size_t used;
} nd_sha256_ctx;

static const uint32_t nd_sha_k[64] = {
    0x428a2f98U, 0x71374491U, 0xb5c0fbcfU, 0xe9b5dba5U,
    0x3956c25bU, 0x59f111f1U, 0x923f82a4U, 0xab1c5ed5U,
    0xd807aa98U, 0x12835b01U, 0x243185beU, 0x550c7dc3U,
    0x72be5d74U, 0x80deb1feU, 0x9bdc06a7U, 0xc19bf174U,
    0xe49b69c1U, 0xefbe4786U, 0x0fc19dc6U, 0x240ca1ccU,
    0x2de92c6fU, 0x4a7484aaU, 0x5cb0a9dcU, 0x76f988daU,
    0x983e5152U, 0xa831c66dU, 0xb00327c8U, 0xbf597fc7U,
    0xc6e00bf3U, 0xd5a79147U, 0x06ca6351U, 0x14292967U,
    0x27b70a85U, 0x2e1b2138U, 0x4d2c6dfcU, 0x53380d13U,
    0x650a7354U, 0x766a0abbU, 0x81c2c92eU, 0x92722c85U,
    0xa2bfe8a1U, 0xa81a664bU, 0xc24b8b70U, 0xc76c51a3U,
    0xd192e819U, 0xd6990624U, 0xf40e3585U, 0x106aa070U,
    0x19a4c116U, 0x1e376c08U, 0x2748774cU, 0x34b0bcb5U,
    0x391c0cb3U, 0x4ed8aa4aU, 0x5b9cca4fU, 0x682e6ff3U,
    0x748f82eeU, 0x78a5636fU, 0x84c87814U, 0x8cc70208U,
    0x90befffaU, 0xa4506cebU, 0xbef9a3f7U, 0xc67178f2U
};

static uint32_t nd_rotr32(uint32_t x, unsigned n) {
    return (x >> n) | (x << (32U - n));
}

static void nd_sha256_block(nd_sha256_ctx *c, const unsigned char *p) {
    uint32_t w[64];
    for (int i = 0; i < 16; ++i) {
        w[i] = ((uint32_t)p[i * 4] << 24) | ((uint32_t)p[i * 4 + 1] << 16) |
               ((uint32_t)p[i * 4 + 2] << 8) | (uint32_t)p[i * 4 + 3];
    }
    for (int i = 16; i < 64; ++i) {
        uint32_t a = w[i - 15], b = w[i - 2];
        uint32_t s0 = nd_rotr32(a, 7) ^ nd_rotr32(a, 18) ^ (a >> 3);
        uint32_t s1 = nd_rotr32(b, 17) ^ nd_rotr32(b, 19) ^ (b >> 10);
        w[i] = w[i - 16] + s0 + w[i - 7] + s1;
    }
    uint32_t a = c->h[0], b = c->h[1], cc = c->h[2], d = c->h[3];
    uint32_t e = c->h[4], f = c->h[5], g = c->h[6], h = c->h[7];
    for (int i = 0; i < 64; ++i) {
        uint32_t s1 = nd_rotr32(e, 6) ^ nd_rotr32(e, 11) ^ nd_rotr32(e, 25);
        uint32_t ch = (e & f) ^ ((~e) & g);
        uint32_t t1 = h + s1 + ch + nd_sha_k[i] + w[i];
        uint32_t s0 = nd_rotr32(a, 2) ^ nd_rotr32(a, 13) ^ nd_rotr32(a, 22);
        uint32_t maj = (a & b) ^ (a & cc) ^ (b & cc);
        uint32_t t2 = s0 + maj;
        h = g;
        g = f;
        f = e;
        e = d + t1;
        d = cc;
        cc = b;
        b = a;
        a = t1 + t2;
    }
    c->h[0] += a; c->h[1] += b; c->h[2] += cc; c->h[3] += d;
    c->h[4] += e; c->h[5] += f; c->h[6] += g; c->h[7] += h;
}

static void nd_sha256_init(nd_sha256_ctx *c) {
    c->h[0] = 0x6a09e667U; c->h[1] = 0xbb67ae85U;
    c->h[2] = 0x3c6ef372U; c->h[3] = 0xa54ff53aU;
    c->h[4] = 0x510e527fU; c->h[5] = 0x9b05688cU;
    c->h[6] = 0x1f83d9abU; c->h[7] = 0x5be0cd19U;
    c->total = 0;
    c->used = 0;
}

static void nd_sha256_update(nd_sha256_ctx *c, const void *data, size_t n) {
    const unsigned char *p = (const unsigned char *)data;
    c->total += (uint64_t)n;
    while (n > 0) {
        size_t take = 64U - c->used;
        if (take > n) { take = n; }
        memcpy(c->buf + c->used, p, take);
        c->used += take;
        p += take;
        n -= take;
        if (c->used == 64U) {
            nd_sha256_block(c, c->buf);
            c->used = 0;
        }
    }
}

static void nd_sha256_final(nd_sha256_ctx *c, unsigned char out[32]) {
    uint64_t bits = c->total * 8U;
    size_t i = c->used;
    c->buf[i++] = 0x80;
    if (i > 56U) {
        while (i < 64U) { c->buf[i++] = 0; }
        nd_sha256_block(c, c->buf);
        i = 0;
    }
    while (i < 56U) { c->buf[i++] = 0; }
    for (int j = 7; j >= 0; --j) {
        c->buf[i++] = (unsigned char)((bits >> (j * 8)) & 0xFFU);
    }
    nd_sha256_block(c, c->buf);
    for (int j = 0; j < 8; ++j) {
        out[j * 4] = (unsigned char)(c->h[j] >> 24);
        out[j * 4 + 1] = (unsigned char)(c->h[j] >> 16);
        out[j * 4 + 2] = (unsigned char)(c->h[j] >> 8);
        out[j * 4 + 3] = (unsigned char)c->h[j];
    }
}

static void nd_sha256_buf(const void *data, size_t n, unsigned char out[32]) {
    nd_sha256_ctx c;
    nd_sha256_init(&c);
    nd_sha256_update(&c, data, n);
    nd_sha256_final(&c, out);
}

static int nd_sha256_file(const char *path, unsigned char out[32]) {
    int fd = open(path, O_RDONLY | O_CLOEXEC);
    if (fd < 0) { return -1; }
    nd_sha256_ctx c;
    nd_sha256_init(&c);
    unsigned char tmp[65536];
    for (;;) {
        ssize_t n = read(fd, tmp, sizeof(tmp));
        if (n == 0) { break; }
        if (n < 0) {
            if (errno == EINTR) { continue; }
            close(fd);
            return -1;
        }
        nd_sha256_update(&c, tmp, (size_t)n);
    }
    close(fd);
    nd_sha256_final(&c, out);
    return 0;
}

static int nd_sha256_self(unsigned char out[32]) {
#ifdef ND_LINUX
    return nd_sha256_file("/proc/self/exe", out);
#else
    uint32_t cap = ND_CACHE_PATH_MAX;
    char *path = (char *)malloc((size_t)cap + 1U);
    if (path == NULL) { return -1; }
    if (_NSGetExecutablePath(path, &cap) != 0) {
        char *grown = (char *)malloc((size_t)cap + 1U);
        free(path);
        if (grown == NULL) { return -1; }
        path = grown;
        uint32_t have = cap;
        if (_NSGetExecutablePath(path, &have) != 0) {
            free(path);
            return -1;
        }
    }
    int rc = nd_sha256_file(path, out);
    free(path);
    return rc;
#endif
}

static uint32_t nd_cu32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t nd_cu64(const unsigned char *p) {
    uint64_t v = 0;
    for (int i = 7; i >= 0; --i) { v = (v << 8) | p[i]; }
    return v;
}

static void nd_put32(unsigned char *p, uint32_t v) {
    p[0] = (unsigned char)v;
    p[1] = (unsigned char)(v >> 8);
    p[2] = (unsigned char)(v >> 16);
    p[3] = (unsigned char)(v >> 24);
}

static void nd_put64(unsigned char *p, uint64_t v) {
    for (int i = 0; i < 8; ++i) {
        p[i] = (unsigned char)(v >> (i * 8));
    }
}

static void nd_hex32(const unsigned char in[32], char out[65]) {
    static const char digits[] = "0123456789abcdef";
    for (int i = 0; i < 32; ++i) {
        out[i * 2] = digits[in[i] >> 4];
        out[i * 2 + 1] = digits[in[i] & 15];
    }
    out[64] = '\0';
}

static int nd_cache_debug_enabled(void) {
    const char *v = getenv("ZINCAR_CACHE_DEBUG");
    return v != NULL && v[0] != '\0' && strcmp(v, "0") != 0;
}

static void nd_cache_note(const char *what, const char *path) {
    if (!nd_cache_debug_enabled()) { return; }
    if (path != NULL) {
        nd_eprintf("zincar: run cache %s %s\n", what, path);
    } else {
        nd_eprintf("zincar: run cache %s\n", what);
    }
}

static char *nd_norm_path(const char *cwd, const char *p) {
    if (p == NULL) { return NULL; }
    size_t cl = cwd ? strlen(cwd) : 0;
    size_t pl = strlen(p);
    if (cl > ND_CACHE_PATH_MAX || pl > ND_CACHE_PATH_MAX) { return NULL; }
    char *raw = (char *)malloc(cl + pl + 2U);
    if (raw == NULL) { return NULL; }
    if (p[0] == '/') {
        memcpy(raw, p, pl + 1U);
    } else {
        size_t o = 0;
        if (cl > 0) {
            memcpy(raw, cwd, cl);
            o = cl;
            if (raw[o - 1] != '/') { raw[o++] = '/'; }
        }
        memcpy(raw + o, p, pl + 1U);
    }
    char *out = (char *)malloc(strlen(raw) + 2U);
    if (out == NULL) { free(raw); return NULL; }
    int absolute = raw[0] == '/';
    size_t o = 0;
    if (absolute) { out[o++] = '/'; }
    size_t root = o;
    size_t i = 0;
    while (raw[i] != '\0') {
        while (raw[i] == '/') { ++i; }
        size_t start = i;
        while (raw[i] != '\0' && raw[i] != '/') { ++i; }
        size_t n = i - start;
        if (n == 0) { break; }
        if (n == 1 && raw[start] == '.') { continue; }
        if (n == 2 && raw[start] == '.' && raw[start + 1] == '.') {
            if (o > root) {
                size_t k = o;
                while (k > root && out[k - 1] != '/') { --k; }
                if (k > root) { --k; }
                o = k;
            }
            continue;
        }
        if (o > root && out[o - 1] != '/') { out[o++] = '/'; }
        if (o + n + 1U >= ND_CACHE_PATH_MAX * 2U) { free(raw); free(out); return NULL; }
        memcpy(out + o, raw + start, n);
        o += n;
    }
    if (o == 0) { out[o++] = '.'; }
    out[o] = '\0';
    free(raw);
    if (o > ND_CACHE_PATH_MAX) { free(out); return NULL; }
    return out;
}

static char *nd_path_join(const char *dir, const char *name) {
    size_t dl = strlen(dir), nl = strlen(name);
    char *out = (char *)malloc(dl + nl + 2U);
    if (out == NULL) { return NULL; }
    memcpy(out, dir, dl);
    out[dl] = '/';
    memcpy(out + dl + 1U, name, nl + 1U);
    return out;
}

static int nd_mkdir_p(const char *path) {
    size_t n = strlen(path);
    if (n == 0 || n >= ND_CACHE_PATH_MAX) { return -1; }
    char *tmp = (char *)malloc(n + 1U);
    if (tmp == NULL) { return -1; }
    memcpy(tmp, path, n + 1U);
    for (size_t i = 1; i <= n; ++i) {
        if (tmp[i] != '/' && tmp[i] != '\0') { continue; }
        char saved = tmp[i];
        tmp[i] = '\0';
        if (tmp[0] != '\0' && strcmp(tmp, "/") != 0) {
            if (mkdir(tmp, 0700) == 0) {
                (void)chmod(tmp, 0700);
            } else if (errno != EEXIST) {
                free(tmp);
                return -1;
            }
        }
        tmp[i] = saved;
    }
    free(tmp);
    struct stat st;
    if (lstat(path, &st) != 0 || !S_ISDIR(st.st_mode) ||
        st.st_uid != geteuid() || (st.st_mode & 0022) != 0) {
        return -1;
    }
    return 0;
}

static char *nd_cache_dir(const char *cwd, const char *arg_dir) {
    const char *env_dir = getenv("ZINCAR_CACHE_DIR");
    const char *base = (arg_dir != NULL && arg_dir[0] != '\0') ? arg_dir :
                       (env_dir != NULL && env_dir[0] != '\0') ? env_dir : NULL;
    char *path = NULL;
    if (base != NULL) {
        path = nd_norm_path(cwd, base);
    } else {
        const char *xdg = getenv("XDG_CACHE_HOME");
        char *root = NULL;
        const char *suffix = NULL;
        if (xdg != NULL && xdg[0] != '\0') {
            root = nd_norm_path(cwd, xdg);
            suffix = "zincar/run";
        } else {
            const char *home = getenv("HOME");
            if (home == NULL || home[0] == '\0') { return NULL; }
            root = nd_norm_path(cwd, home);
#ifdef ND_MACOS
            suffix = "Library/Caches/zincar/run";
#else
            suffix = ".cache/zincar/run";
#endif
        }
        if (root == NULL) { return NULL; }
        path = nd_path_join(root, suffix);
        free(root);
    }
    if (path == NULL || strlen(path) >= ND_CACHE_PATH_MAX) {
        free(path);
        return NULL;
    }
    if (nd_mkdir_p(path) != 0) {
        free(path);
        return NULL;
    }
    return path;
}

static int nd_receipt_valid(const unsigned char *receipt, size_t len,
                            const char *cwd, const char *main_abs,
                            const unsigned char main_digest[32]) {
    if (len < ND_RECEIPT_HEADER || len > ND_CACHE_MAX_RECEIPT) { return 0; }
    uint64_t count = nd_cu64(receipt);
    if (count < 1U || count > ND_RECEIPT_MAX_FILES) { return 0; }
    size_t body = (size_t)count * ND_RECEIPT_RECORD;
    if (len != ND_RECEIPT_HEADER + body) { return 0; }
    unsigned char digest[32];
    nd_sha256_buf(receipt + ND_RECEIPT_HEADER, body, digest);
    if (memcmp(digest, receipt + 8, 32) != 0) { return 0; }
    int saw_main = 0;
    for (uint64_t i = 0; i < count; ++i) {
        const unsigned char *rec = receipt + ND_RECEIPT_HEADER + i * ND_RECEIPT_RECORD;
        const unsigned char *nul = (const unsigned char *)memchr(rec, 0, ND_RECEIPT_PATH);
        if (nul == NULL || nul == rec) { return 0; }
        size_t plen = (size_t)(nul - rec);
        if (plen >= ND_CACHE_PATH_MAX) { return 0; }
        char path[ND_CACHE_PATH_MAX];
        memcpy(path, rec, plen);
        path[plen] = '\0';
        if (strncmp(path, "@stdlib/", 8) == 0) { continue; }
        char *full = nd_norm_path(cwd, path);
        if (full == NULL) { return 0; }
        int is_main = main_abs != NULL && strcmp(full, main_abs) == 0;
        unsigned char current[32];
        int ok = nd_sha256_file(full, current) == 0 &&
                 memcmp(current, rec + ND_RECEIPT_PATH, 32) == 0;
        free(full);
        if (!ok) { return 0; }
        if (is_main && memcmp(current, main_digest, 32) == 0) { saw_main = 1; }
    }
    return main_abs == NULL || saw_main;
}

static int nd_image_valid(const unsigned char *img, size_t len) {
#ifdef ND_LINUX
    return nd_check_elf(img, len) == 0;
#else
    nd_macho_image info;
    return nd_parse_macho(img, len, &info) == 0;
#endif
}

static int nd_cache_key(const unsigned char toolchain[32], int safety, int opt,
                        const char *stack_flag, const char *stdlib_flag,
                        const char *main_abs, const unsigned char main_digest[32],
                        unsigned char key[32]) {
    char flags[512];
    int n = snprintf(flags, sizeof(flags), "target=%s\nmode=%s\nstack=%s\nopt=%d\n",
                     ND_HOST_TARGET, safety == 2 ? "raw" : "safe",
                     stack_flag != NULL ? stack_flag : "", opt);
    if (n <= 0 || (size_t)n >= sizeof(flags)) { return -1; }
    nd_sha256_ctx c;
    nd_sha256_init(&c);
    nd_sha256_update(&c, "zincar-run-cache-v1", 20U);
    nd_sha256_update(&c, toolchain, 32U);
    nd_sha256_update(&c, flags, (size_t)n);
    const char *stdlib = stdlib_flag != NULL ? stdlib_flag : "";
    nd_sha256_update(&c, stdlib, strlen(stdlib) + 1U);
    nd_sha256_update(&c, main_abs, strlen(main_abs) + 1U);
    nd_sha256_update(&c, main_digest, 32U);
    nd_sha256_final(&c, key);
    return 0;
}

static int nd_cache_load(const char *dir, const unsigned char key[32],
                         const char *main_abs, const unsigned char main_digest[32],
                         unsigned char **img_out, size_t *len_out) {
    char hex[65];
    nd_hex32(key, hex);
    char name[80];
    snprintf(name, sizeof(name), "%s.zrun", hex);
    char *path = nd_path_join(dir, name);
    if (path == NULL) { return 0; }
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    free(path);
    if (fd < 0) { return 0; }
    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) ||
        st.st_uid != geteuid() || (st.st_mode & 0077) != 0 ||
        st.st_size < (off_t)ND_CACHE_HEADER ||
        (uint64_t)st.st_size > (uint64_t)ND_CACHE_MAX_IMAGE + ND_CACHE_HEADER +
                                ND_CACHE_MAX_RECEIPT + ND_CACHE_PATH_MAX) {
        close(fd);
        return 0;
    }
    size_t size = (size_t)st.st_size;
    unsigned char *data = (unsigned char *)malloc(size);
    if (data == NULL) { close(fd); return 0; }
    size_t got = 0;
    while (got < size) {
        ssize_t n = read(fd, data + got, size - got);
        if (n == 0) { break; }
        if (n < 0) {
            if (errno == EINTR) { continue; }
            break;
        }
        got += (size_t)n;
    }
    close(fd);
    if (got != size) { free(data); return 0; }
    if (memcmp(data, ND_CACHE_MAGIC, 8) != 0 ||
        nd_cu32(data + 8) != ND_CACHE_FORMAT || memcmp(data + 16, key, 32) != 0) {
        free(data);
        return 0;
    }
    const unsigned char *image_sha = data + 48;
    uint64_t image_len64 = nd_cu64(data + 80);
    uint32_t cwd_len = nd_cu32(data + 88);
    uint32_t receipt_len = nd_cu32(data + 92);
    if (image_len64 > ND_CACHE_MAX_IMAGE || cwd_len < 2U ||
        cwd_len > ND_CACHE_PATH_MAX || receipt_len < ND_RECEIPT_HEADER ||
        receipt_len > ND_CACHE_MAX_RECEIPT) {
        free(data);
        return 0;
    }
    size_t image_len = (size_t)image_len64;
    if ((size_t)cwd_len + (size_t)receipt_len > size - ND_CACHE_HEADER ||
        ND_CACHE_HEADER + (size_t)cwd_len + (size_t)receipt_len + image_len != size) {
        free(data);
        return 0;
    }
    const unsigned char *cwd_bytes = data + ND_CACHE_HEADER;
    const unsigned char *receipt = cwd_bytes + cwd_len;
    const unsigned char *image = receipt + receipt_len;
    if (cwd_bytes[cwd_len - 1U] != '\0' ||
        memchr(cwd_bytes, 0, cwd_len - 1U) != NULL) {
        free(data);
        return 0;
    }
    char *cwd = (char *)malloc(cwd_len);
    if (cwd == NULL) { free(data); return 0; }
    memcpy(cwd, cwd_bytes, cwd_len);
    int valid = nd_receipt_valid(receipt, receipt_len, cwd, main_abs, main_digest);
    free(cwd);
    if (!valid) { free(data); return 0; }
    unsigned char digest[32];
    nd_sha256_buf(image, image_len, digest);
    if (memcmp(digest, image_sha, 32) != 0 || !nd_image_valid(image, image_len)) {
        free(data);
        return 0;
    }
    unsigned char *copy = (unsigned char *)malloc(image_len);
    if (copy == NULL) { free(data); return 0; }
    memcpy(copy, image, image_len);
    free(data);
    *img_out = copy;
    *len_out = image_len;
    return 1;
}

static int nd_cache_publish(const char *dir, const unsigned char key[32],
                            const char *cwd, const unsigned char *receipt,
                            size_t receipt_len, const unsigned char *image,
                            size_t image_len, const char *main_abs,
                            const unsigned char main_digest[32]) {
    if (image_len > ND_CACHE_MAX_IMAGE || receipt_len < ND_RECEIPT_HEADER ||
        receipt_len > ND_CACHE_MAX_RECEIPT) { return -1; }
    if (!nd_receipt_valid(receipt, receipt_len, cwd, main_abs, main_digest)) {
        return -1;
    }
    size_t cwd_len = strlen(cwd) + 1U;
    if (cwd_len < 2U || cwd_len > ND_CACHE_PATH_MAX) { return -1; }
    if (ND_CACHE_HEADER + cwd_len + receipt_len + image_len < image_len) { return -1; }
    size_t total = ND_CACHE_HEADER + cwd_len + receipt_len + image_len;
    unsigned char *entry = (unsigned char *)malloc(total);
    if (entry == NULL) { return -1; }
    memset(entry, 0, ND_CACHE_HEADER);
    memcpy(entry, ND_CACHE_MAGIC, 8);
    nd_put32(entry + 8, ND_CACHE_FORMAT);
    memcpy(entry + 16, key, 32);
    nd_sha256_buf(image, image_len, entry + 48);
    nd_put64(entry + 80, (uint64_t)image_len);
    nd_put32(entry + 88, (uint32_t)cwd_len);
    nd_put32(entry + 92, (uint32_t)receipt_len);
    memcpy(entry + ND_CACHE_HEADER, cwd, cwd_len);
    memcpy(entry + ND_CACHE_HEADER + cwd_len, receipt, receipt_len);
    memcpy(entry + ND_CACHE_HEADER + cwd_len + receipt_len, image, image_len);

    char hex[65];
    nd_hex32(key, hex);
    char name[80];
    snprintf(name, sizeof(name), "%s.zrun", hex);
    char *final_path = nd_path_join(dir, name);
    if (final_path == NULL) { free(entry); return -1; }
    char temp_name[128];
    snprintf(temp_name, sizeof(temp_name), ".tmp.%ld.%s", (long)getpid(), hex);
    char *temp_path = nd_path_join(dir, temp_name);
    if (temp_path == NULL) { free(final_path); free(entry); return -1; }
    int rc = -1;
    int fd = open(temp_path, O_WRONLY | O_CREAT | O_EXCL | O_CLOEXEC | O_NOFOLLOW, 0600);
    if (fd >= 0) {
        int ok = fchmod(fd, 0600) == 0 && nd_write_all(fd, entry, total) == 0 &&
                 fsync(fd) == 0;
        if (close(fd) != 0) { ok = 0; }
        if (ok && rename(temp_path, final_path) == 0) {
            rc = 0;
        }
    }
    if (rc != 0) { (void)unlink(temp_path); }
    free(temp_path);
    free(final_path);
    free(entry);
    return rc;
}

static int nd_cache_lock(const char *dir, const unsigned char key[32]) {
    char hex[65];
    nd_hex32(key, hex);
    char name[80];
    snprintf(name, sizeof(name), "%s.lock", hex);
    char *path = nd_path_join(dir, name);
    if (path == NULL) { return -1; }
    int fd = open(path, O_RDWR | O_CREAT | O_CLOEXEC | O_NOFOLLOW, 0600);
    free(path);
    if (fd < 0) { return -1; }
    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) ||
        st.st_uid != geteuid() || (st.st_mode & 0077) != 0 ||
        fchmod(fd, 0600) != 0) {
        close(fd);
        return -1;
    }
    int r;
    do {
        r = flock(fd, LOCK_EX);
    } while (r != 0 && errno == EINTR);
    if (r != 0) { close(fd); return -1; }
    return fd;
}

static int nd_cache_compile_lock(int fd) {
    if (fd < 0) { return -1; }
    (void)flock(fd, LOCK_UN);
    return close(fd);
}

/* ---------------------------------------------------------------- run command */

static int nd_parse_stack(const char *v) {
    if (strcmp(v, "compiler") == 0) { return 1; }
    size_t n = strlen(v);
    if (n <= 3 || strcmp(v + n - 3, "MiB") != 0) { return 0; }
    size_t digits = n - 3;
    if (digits < 1 || digits > 4 || v[0] < '1' || v[0] > '9') { return 0; }
    int value = 0;
    for (size_t i = 0; i < digits; ++i) {
        if (v[i] < '0' || v[i] > '9') { return 0; }
        value = value * 10 + (v[i] - '0');
    }
    return value >= 1 && value <= 1024;
}

static char *nd_read_receipt(const char *path, size_t *len_out) {
    int fd = open(path, O_RDONLY | O_CLOEXEC | O_NOFOLLOW);
    if (fd < 0) { return NULL; }
    struct stat st;
    if (fstat(fd, &st) != 0 || !S_ISREG(st.st_mode) ||
        st.st_size < (off_t)ND_RECEIPT_HEADER ||
        (uint64_t)st.st_size > (uint64_t)ND_CACHE_MAX_RECEIPT) {
        close(fd);
        return NULL;
    }
    size_t size = (size_t)st.st_size;
    unsigned char *data = (unsigned char *)malloc(size);
    if (data == NULL) { close(fd); return NULL; }
    size_t got = 0;
    while (got < size) {
        ssize_t n = read(fd, data + got, size - got);
        if (n == 0) { break; }
        if (n < 0) {
            if (errno == EINTR) { continue; }
            break;
        }
        got += (size_t)n;
    }
    close(fd);
    if (got != size) { free(data); return NULL; }
    *len_out = size;
    return (char *)data;
}

static int nd_run_command(int argc, char **argv) {
    const char *src = NULL;
    int safety = 0;
    int opt = 1;
    int saw_stack = 0;
    const char *stack_flag = NULL;
    const char *stdlib_flag = NULL;
    int use_cache = 0;
    const char *cache_dir_arg = NULL;
    char **prog = (char **)calloc((size_t)argc + 1U, sizeof(char *));
    if (prog == NULL) { return nd_fail("out of memory"); }
    int nprog = 0;
    int ai = 2;
    while (ai < argc) {
        char *a = argv[ai];
        if (strcmp(a, "--") == 0) {
            for (++ai; ai < argc; ++ai) { prog[nprog++] = argv[ai]; }
            break;
        }
        if (strcmp(a, "-h") == 0 || strcmp(a, "--help") == 0) {
            free(prog);
            return nd_usage(1);
        }
        if (strcmp(a, "--opt") == 0) {
            opt = 1;
        } else if (strcmp(a, "--no-opt") == 0) {
            opt = 0;
        } else if (strcmp(a, "--cache") == 0) {
            use_cache = 1;
        } else if (strncmp(a, "--cache-dir=", 12) == 0) {
            if (a[12] == '\0') { free(prog); return nd_usage(0); }
            cache_dir_arg = a + 12;
        } else if (strcmp(a, "--cache-dir") == 0) {
            if (ai + 1 >= argc || argv[ai + 1][0] == '\0') {
                free(prog);
                return nd_usage(0);
            }
            cache_dir_arg = argv[++ai];
        } else if (strcmp(a, "--safe") == 0) {
            if (safety == 2) { return nd_bad("--safe and --raw are mutually exclusive"); }
            safety = 1;
        } else if (strcmp(a, "--raw") == 0) {
            if (safety == 1) { return nd_bad("--safe and --raw are mutually exclusive"); }
            safety = 2;
        } else if (strcmp(a, "--stack-guard") == 0) {
            return nd_bad("single-file JIT run does not support --stack-guard; use zincar build --stack-guard ...");
        } else if (strncmp(a, "--stack=", 8) == 0) {
            if (saw_stack != 0) { return nd_bad("--stack may be specified only once"); }
            const char *v = a + 8;
            if (strcmp(v, "auto") == 0) {
                return nd_bad("single-file JIT run does not support --stack=auto; use zincar build --stack=auto ...");
            }
            if (nd_parse_stack(v) == 0) {
                return nd_bad("--stack expects 1MiB..1024MiB, compiler or auto");
            }
            stack_flag = a;
            saw_stack = 1;
        } else if (strncmp(a, "--target=", 9) == 0) {
            const char *v = a + 9;
            if (strcmp(v, ND_HOST_TARGET) != 0) {
                return nd_bad("single-file JIT run targets the host " ND_HOST_TARGET
                              " (got --target=%s); use zincar build --target=%s for cross output",
                              v, v);
            }
        } else if (strcmp(a, "--backend=llvm") == 0) {
            return nd_bad("single-file JIT run requires the native backend (got --backend=llvm); "
                          "LLVM is opt-in with an external Clang and outside the standalone driver; "
                          "use zincar build --backend=llvm");
        } else if (strcmp(a, "--backend=native") == 0) {
            /* accepted for CLI parity */
        } else if (strncmp(a, "--backend=", 10) == 0) {
            return nd_bad("unknown --backend=%s (expected native / llvm)", a + 10);
        } else if (strcmp(a, "--module-source") == 0 || strncmp(a, "--module-source=", 16) == 0) {
            return nd_bad("single-file JIT run does not accept --module-source; use an explicit include "
                          "or zincar build --module-source ...");
        } else if (strncmp(a, "--stdlib-root=", 14) == 0) {
            if (a[14] == '\0') { return nd_usage(0); }
            stdlib_flag = a;
        } else if (strcmp(a, "--stdlib-root") == 0) {
            if (ai + 1 >= argc || argv[ai + 1][0] == '\0') { return nd_usage(0); }
            const char *v = argv[++ai];
            size_t n = strlen(v) + 16U;
            char *flag = (char *)malloc(n);
            if (flag == NULL) { return nd_fail("out of memory"); }
            snprintf(flag, n, "--stdlib-root=%s", v);
            stdlib_flag = flag;
        } else if (strcmp(a, "-o") == 0 || strncmp(a, "--llvm-O=", 9) == 0 ||
                   strncmp(a, "--bootstrap=", 12) == 0) {
            return nd_bad("-o, --llvm-O and --bootstrap select build behavior and are not supported by "
                          "single-file JIT run; use zincar build");
        } else if (a[0] == '-') {
            return nd_usage(0);
        } else if (src == NULL) {
            src = a;
        } else {
            prog[nprog++] = a;
            for (++ai; ai < argc; ++ai) { prog[nprog++] = argv[ai]; }
            break;
        }
        ++ai;
    }
    if (cache_dir_arg != NULL && !use_cache) {
        return nd_bad("--cache-dir requires --cache");
    }
    if (src == NULL) {
        return nd_bad("bare 'zincar run' is reserved for future project mode and is not implemented; "
                      "run a single file: zincar run ./script.zcr -- args, or use 'zincar build' then "
                      "execute the artifact");
    }
    prog[nprog] = NULL;

    char *cwd = nd_getcwd();
    if (cwd == NULL) {
        return nd_fail("cannot determine current directory");
    }
    size_t cwd_flag_len = strlen(cwd) + 16U;
    char *cwd_flag = (char *)malloc(cwd_flag_len);
    if (cwd_flag == NULL) { return nd_fail("out of memory"); }
    snprintf(cwd_flag, cwd_flag_len, "--source-cwd=%s", cwd);

    char **script_argv = (char **)calloc((size_t)nprog + 2U, sizeof(char *));
    if (script_argv == NULL) { return nd_fail("out of memory"); }
    script_argv[0] = (char *)src;
    for (int i = 0; i < nprog; ++i) { script_argv[1 + i] = prog[i]; }
    script_argv[1 + nprog] = NULL;

    int cache_ready = 0;
    int cache_lock = -1;
    char *cache_dir = NULL;
    char *receipt_path = NULL;
    char *main_abs = NULL;
    unsigned char toolchain[32];
    unsigned char main_digest[32];
    unsigned char cache_key[32];
    if (use_cache) {
        main_abs = nd_norm_path(cwd, src);
        if (main_abs == NULL) {
            nd_cache_note("unavailable: invalid source path", NULL);
        } else if (nd_sha256_file(main_abs, main_digest) != 0) {
            nd_cache_note("unavailable: cannot hash source", NULL);
        } else if (nd_sha256_self(toolchain) != 0) {
            nd_cache_note("unavailable: cannot hash executable", NULL);
        } else if (nd_cache_key(toolchain, safety, opt, stack_flag, stdlib_flag,
                                main_abs, main_digest, cache_key) != 0) {
            nd_cache_note("unavailable: cannot build key", NULL);
        } else {
            cache_dir = nd_cache_dir(cwd, cache_dir_arg);
            if (cache_dir == NULL) {
                nd_cache_note("unavailable: cache directory is not private or cannot be created", NULL);
            } else {
                cache_ready = 1;
            }
        }
    }
    if (cache_ready) {
        unsigned char *hit = NULL;
        size_t hit_len = 0;
        if (nd_cache_load(cache_dir, cache_key, main_abs, main_digest, &hit, &hit_len)) {
            nd_cache_note("hit", cache_dir);
            int hrc = nd_exec_image(hit, hit_len, script_argv, 1 + nprog);
            free(hit);
            free(cwd);
            free(cwd_flag);
            free(script_argv);
            free(prog);
            free(main_abs);
            free(cache_dir);
            return hrc;
        }
        cache_lock = nd_cache_lock(cache_dir, cache_key);
        if (cache_lock < 0) {
            nd_cache_note("unavailable: cannot lock cache entry", NULL);
            cache_ready = 0;
        } else if (nd_cache_load(cache_dir, cache_key, main_abs, main_digest, &hit, &hit_len)) {
            nd_cache_note("hit", cache_dir);
            int hrc = nd_exec_image(hit, hit_len, script_argv, 1 + nprog);
            free(hit);
            (void)nd_cache_compile_lock(cache_lock);
            free(cwd);
            free(cwd_flag);
            free(script_argv);
            free(prog);
            free(main_abs);
            free(cache_dir);
            return hrc;
        } else {
            nd_cache_note("miss", cache_dir);
            size_t rp_len = strlen(cache_dir) + 64U;
            receipt_path = (char *)malloc(rp_len);
            if (receipt_path == NULL) {
                cache_ready = 0;
            } else {
                snprintf(receipt_path, rp_len, "%s/.receipt.%ld", cache_dir, (long)getpid());
                (void)unlink(receipt_path);
            }
        }
    }

    char *receipt_flag = NULL;
    char *cc_argv[20];
    int cn = 0;
    cc_argv[cn++] = (char *)"zincar";
    cc_argv[cn++] = (char *)src;
    cc_argv[cn++] = (char *)ND_TARGET_STR;
    cc_argv[cn++] = cwd_flag;
    cc_argv[cn++] = (char *)ND_EMIT_STR;
    cc_argv[cn++] = (char *)(stdlib_flag ? stdlib_flag : "--embedded-std");
    cc_argv[cn++] = (char *)(opt ? "--opt" : "--no-opt");
    if (safety != 2) { cc_argv[cn++] = (char *)"--safe"; }
    if (stack_flag != NULL) { cc_argv[cn++] = (char *)stack_flag; }
    if (cache_ready && receipt_path != NULL) {
        size_t rfl = strlen(receipt_path) + 32U;
        receipt_flag = (char *)malloc(rfl);
        if (receipt_flag != NULL) {
            snprintf(receipt_flag, rfl, "--source-receipt=%s", receipt_path);
            cc_argv[cn++] = receipt_flag;
        } else {
            cache_ready = 0;
        }
    }
    cc_argv[cn] = NULL;

    nd_buf asm_buf = {NULL, 0, 0};
    int rc = nd_capture_tool(zc_compiler_main, cn, cc_argv, &asm_buf);
    if (rc != 0) {
        free(asm_buf.data);
        if (receipt_path != NULL) { (void)unlink(receipt_path); }
        if (cache_lock >= 0) { (void)nd_cache_compile_lock(cache_lock); }
        free(receipt_flag);
        free(receipt_path);
        free(cwd);
        free(cwd_flag);
        free(script_argv);
        free(prog);
        free(main_abs);
        free(cache_dir);
        return rc;
    }
    free(receipt_flag);
    nd_buf img_buf = {NULL, 0, 0};
    rc = nd_run_assembler(asm_buf.data, asm_buf.len, ND_TARGET_STR, &img_buf);
    free(asm_buf.data);
    if (rc != 0) {
        free(img_buf.data);
        if (receipt_path != NULL) { (void)unlink(receipt_path); }
        if (cache_lock >= 0) { (void)nd_cache_compile_lock(cache_lock); }
        free(receipt_path);
        free(cwd);
        free(cwd_flag);
        free(script_argv);
        free(prog);
        free(main_abs);
        free(cache_dir);
        return rc;
    }

    if (cache_ready && receipt_path != NULL) {
        size_t receipt_len = 0;
        char *receipt = nd_read_receipt(receipt_path, &receipt_len);
        if (receipt != NULL) {
            if (nd_cache_publish(cache_dir, cache_key, cwd,
                                 (const unsigned char *)receipt, receipt_len,
                                 img_buf.data, img_buf.len,
                                 main_abs, main_digest) != 0) {
                nd_cache_note("publish failed", cache_dir);
            }
            free(receipt);
        }
    }
    if (receipt_path != NULL) { (void)unlink(receipt_path); }
    if (cache_lock >= 0) { (void)nd_cache_compile_lock(cache_lock); }

    rc = nd_exec_image(img_buf.data, img_buf.len, script_argv, 1 + nprog);
    free(img_buf.data);
    free(script_argv);
    free(prog);
    free(cwd);
    free(cwd_flag);
    free(receipt_path);
    free(main_abs);
    free(cache_dir);
    return rc;
}

#endif

/* ---------------------------------------------------------------- main */

int main(int argc, char **argv) {
    if (argc == 2 && (strcmp(argv[1], "--version") == 0 || strcmp(argv[1], "-V") == 0)) {
        puts("zincar " ND_BUILD_VERSION " (" ND_HOST_TARGET ")");
        return 0;
    }
    if (argc == 2 && (strcmp(argv[1], "--help") == 0 || strcmp(argv[1], "-h") == 0)) {
        return nd_usage(1);
    }
    if (argc >= 2 && strcmp(argv[1], "run") == 0) {
#ifdef ND_MACOS_INTEL
        return nd_bad("standalone Intel macOS run is not implemented; use the installed zincar launcher");
#else
        return nd_run_command(argc, argv);
#endif
    }
    const int fmt = argc >= 2 && strcmp(argv[1], "fmt") == 0;
    if (fmt) {
        argv[1] = argv[0];
        ++argv;
        --argc;
    }
    uint64_t *sp = nd_startup_block(argc, argv);
    if (sp == NULL) { return nd_fail("out of memory"); }
    int ok = 0;
    int64_t rc = fmt
        ? nd_call_three(zc_fmt_main, (int64_t)(uintptr_t)sp, 0, 0, &ok)
        : nd_call_three(zc_drive, (int64_t)(uintptr_t)sp,
                        (int64_t)(uintptr_t)ND_TARGET_STR,
                        (int64_t)(uintptr_t)ND_EMIT_STR, &ok);
    free(sp);
    if (!ok) { return nd_fail("cannot allocate compiler stack"); }
    return (int)(rc & 255);
}
