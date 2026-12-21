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
 * Supported host targets are Linux x86-64 and macOS arm64. Other hosts fail at
 * build time; AOT cross-output stays available through the source launcher.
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
#elif defined(__APPLE__) && (defined(__arm64__) || defined(__aarch64__))
#define ND_MACOS 1
#define ND_TARGET_STR "--target=macos-aarch64"
#define ND_EMIT_STR "--emit=asm"
#define ND_HOST_TARGET "macos-aarch64"
#define ND_MAP_ANON MAP_ANON
#include <libkern/OSCacheControl.h>
#include <mach-o/loader.h>
#include <pthread.h>
#else
#error "tools/native_driver_host.c supports only Linux x86-64 and macOS arm64"
#endif

static void nd_reset_child_signals(void) {
    signal(SIGPIPE, SIG_DFL);
#ifdef SIGXFZ
    signal(SIGXFZ, SIG_DFL);
#endif
#ifdef SIGXFSZ
    signal(SIGXFSZ, SIG_DFL);
#endif
}

/* The linked Zincar C-ABI object. */
extern int64_t zc_drive(int64_t sp, int64_t target, int64_t emit);
extern int64_t zc_compiler_main(int64_t h, int64_t sp, int64_t unused);
extern int64_t zc_assembler_main(int64_t h, int64_t sp, int64_t unused);
extern char **environ;

/* Compiler and assembler run in child main threads on a large private stack;
 * the compiler's lowering arena alone is 64 MiB and its worst-case recursive
 * frames need the same budget the source bootstrap uses. */
#define ND_STACK_MIB 1024U

extern int64_t nd_call_on_stack(void *top, int64_t (*fn)(int64_t, int64_t, int64_t),
                                int64_t a, int64_t b, int64_t c);

#ifdef ND_LINUX
__asm__(
    ".text\n"
    ".globl nd_call_on_stack\n"
    ".type nd_call_on_stack,@function\n"
    "nd_call_on_stack:\n"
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
    ".size nd_call_on_stack,.-nd_call_on_stack\n"
    ".section .note.GNU-stack,\"\",@progbits\n");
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
    fprintf(out, "usage: zincar build FILE [-o OUT] [" ND_TARGET_STR "] [--opt] [--safe|--raw]\n");
    fprintf(out, "       zincar check FILE [" ND_TARGET_STR "] [--safe|--raw] [--opt]\n");
    fprintf(out, "       zincar run FILE [" ND_TARGET_STR "] [--opt] [--safe|--raw] [--stack=NMiB|compiler] -- [args...]\n");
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
    nd_signal = 0;
    nd_child = pid;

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

static int nd_run_command(int argc, char **argv) {
    const char *src = NULL;
    int safety = 0;
    int saw_stack = 0;
    const char *stack_flag = NULL;
    const char *stdlib_flag = NULL;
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
            return nd_usage(1);
        }
        if (strcmp(a, "--opt") == 0) {
            /* Single-file run is optimized by default; --opt is idempotent. */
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

    char *cc_argv[16];
    int cn = 0;
    cc_argv[cn++] = (char *)"zincar";
    cc_argv[cn++] = (char *)src;
    cc_argv[cn++] = (char *)ND_TARGET_STR;
    cc_argv[cn++] = cwd_flag;
    cc_argv[cn++] = (char *)ND_EMIT_STR;
    cc_argv[cn++] = (char *)(stdlib_flag ? stdlib_flag : "--embedded-std");
    cc_argv[cn++] = (char *)"--opt";
    if (safety != 2) { cc_argv[cn++] = (char *)"--safe"; }
    if (stack_flag != NULL) { cc_argv[cn++] = (char *)stack_flag; }
    cc_argv[cn] = NULL;

    nd_buf asm_buf = {NULL, 0, 0};
    int rc = nd_capture_tool(zc_compiler_main, cn, cc_argv, &asm_buf);
    if (rc != 0) {
        free(asm_buf.data);
        return rc;
    }
    nd_buf img_buf = {NULL, 0, 0};
    rc = nd_run_assembler(asm_buf.data, asm_buf.len, ND_TARGET_STR, &img_buf);
    free(asm_buf.data);
    if (rc != 0) {
        free(img_buf.data);
        return rc;
    }

    char **script_argv = (char **)calloc((size_t)nprog + 2U, sizeof(char *));
    if (script_argv == NULL) { return nd_fail("out of memory"); }
    script_argv[0] = (char *)src;
    for (int i = 0; i < nprog; ++i) { script_argv[1 + i] = prog[i]; }
    script_argv[1 + nprog] = NULL;
    rc = nd_exec_image(img_buf.data, img_buf.len, script_argv, 1 + nprog);
    free(img_buf.data);
    free(script_argv);
    free(prog);
    free(cwd);
    free(cwd_flag);
    return rc;
}

/* ---------------------------------------------------------------- main */

int main(int argc, char **argv) {
    if (argc >= 2 && strcmp(argv[1], "run") == 0) {
        return nd_run_command(argc, argv);
    }
    uint64_t *sp = nd_startup_block(argc, argv);
    if (sp == NULL) { return nd_fail("out of memory"); }
    int ok = 0;
    int64_t rc = nd_call_three(zc_drive, (int64_t)(uintptr_t)sp,
                               (int64_t)(uintptr_t)ND_TARGET_STR,
                               (int64_t)(uintptr_t)ND_EMIT_STR, &ok);
    free(sp);
    if (!ok) { return nd_fail("cannot allocate compiler stack"); }
    return (int)(rc & 255);
}
