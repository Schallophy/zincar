/* Execute only the installed Zincar assembler's freestanding Intel image.
 * Not a general Mach-O loader. The Intel standard-assembly emitter uses
 * PC-relative calls/data references, so an anonymous slide needs no fixups.
 */
#define _DARWIN_C_SOURCE
#include <errno.h>
#include <mach-o/loader.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#if !defined(__APPLE__) || !defined(__x86_64__)
#error "Intel macOS only"
#endif

#define LIMIT (32U * 1024U * 1024U)
#define IMAGE_BASE UINT64_C(0x100000000)
#define MACH_PAGE 4096

static int fail(const char *detail) {
    fprintf(stderr, "zincar: Intel JIT: %s\n", detail);
    return 1;
}

static int get_exact(int fd, void *buf, size_t n) {
    uint8_t *p = buf;
    while (n) {
        ssize_t got = read(fd, p, n);
        if (got < 0 && errno == EINTR) { continue; }
        if (got <= 0) { return -1; }
        p += got;
        n -= (size_t)got;
    }
    return 0;
}

static int segment(const uint8_t **pos, const uint8_t *end, const char *name,
                   struct segment_command_64 *out) {
    if ((size_t)(end - *pos) < sizeof(*out)) { return 0; }
    memcpy(out, *pos, sizeof(*out));
    *pos += sizeof(*out);
    return out->cmd == LC_SEGMENT_64 && out->cmdsize == sizeof(*out) &&
           strncmp(out->segname, name, sizeof(out->segname)) == 0 && out->nsects == 0 &&
           out->flags == 0 && out->filesize <= out->vmsize;
}

static uint64_t u64(const uint8_t *p) {
    uint64_t value;
    memcpy(&value, p, sizeof(value));
    return value;
}

static uint32_t u32(const uint8_t *p) {
    uint32_t value;
    memcpy(&value, p, sizeof(value));
    return value;
}

static void *map_image(const uint8_t *blob, size_t n, size_t *entry) {
    struct mach_header_64 h;
    if (n < sizeof(h)) { return NULL; }
    memcpy(&h, blob, sizeof(h));
    if (h.magic != MH_MAGIC_64 || h.cputype != CPU_TYPE_X86_64 ||
        h.cpusubtype != CPU_SUBTYPE_X86_64_ALL || h.filetype != MH_EXECUTE ||
        h.flags != 0 || h.reserved != 0 || (h.ncmds != 5 && h.ncmds != 6) ||
        h.sizeofcmds != 416 + (h.ncmds == 6 ? 72 : 0) ||
        h.sizeofcmds >= n - sizeof(h)) { return NULL; }
    const size_t entry_offset = sizeof(h) + h.sizeofcmds;
    const uint8_t *p = blob + sizeof(h), *end = blob + entry_offset;
    struct segment_command_64 zero, text, data = {0}, link;
    if (!segment(&p, end, "__PAGEZERO", &zero) || !segment(&p, end, "__TEXT", &text) ||
        (h.ncmds == 6 && !segment(&p, end, "__DATA", &data)) ||
        !segment(&p, end, "__LINKEDIT", &link) || end - p != 184 + 16) { return NULL; }
    if (zero.vmaddr != 0 || zero.vmsize != IMAGE_BASE || zero.fileoff != 0 ||
        zero.filesize != 0 || zero.maxprot != 0 || zero.initprot != 0 ||
        text.vmaddr != IMAGE_BASE || text.fileoff != 0 ||
        text.vmsize != text.filesize || text.filesize <= entry_offset ||
        text.filesize > n || text.initprot != (VM_PROT_READ | VM_PROT_EXECUTE) ||
        text.maxprot != (VM_PROT_READ | VM_PROT_WRITE | VM_PROT_EXECUTE)) { return NULL; }
    if (h.ncmds == 6 &&
        (data.vmaddr != IMAGE_BASE + text.vmsize || data.fileoff != text.vmsize ||
         data.vmsize > LIMIT - text.vmsize || data.filesize > n - text.filesize ||
         (data.filesize != 0 && data.filesize != data.vmsize) ||
         data.initprot != (VM_PROT_READ | VM_PROT_WRITE) ||
         data.maxprot != (VM_PROT_READ | VM_PROT_WRITE))) { return NULL; }
    if (link.vmaddr != IMAGE_BASE + text.vmsize + data.vmsize ||
        link.fileoff != text.filesize + data.filesize ||
        link.filesize != n - link.fileoff || link.filesize == 0 ||
        link.initprot != VM_PROT_READ || link.maxprot != VM_PROT_READ) { return NULL; }
    // x86_THREAD_STATE64 and x86_THREAD_STATE64_COUNT, followed by the RIP slot.
    if (u32(p) != LC_UNIXTHREAD || u32(p + 4) != 184 || u32(p + 8) != 4 ||
        u32(p + 12) != 42 || u64(p + 16 + 16 * 8) != IMAGE_BASE + entry_offset ||
        u32(p + 184) != LC_CODE_SIGNATURE || u32(p + 188) != 16 ||
        u32(p + 192) != link.fileoff || u32(p + 196) != link.filesize) { return NULL; }
    // Never let the executable and writable spans share an OS page.
    if (sysconf(_SC_PAGESIZE) != MACH_PAGE || text.vmsize % MACH_PAGE ||
        data.vmsize % MACH_PAGE) { return NULL; }
    size_t span = (size_t)(text.vmsize + data.vmsize);
    uint8_t *mem = mmap(NULL, span, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANON, -1, 0);
    if (mem == MAP_FAILED) { return NULL; }
    memcpy(mem, blob, (size_t)(text.filesize + data.filesize));
    if (mprotect(mem, (size_t)text.vmsize, PROT_READ | PROT_EXEC) != 0) {
        munmap(mem, span);
        return NULL;
    }
    *entry = entry_offset;
    return mem;
}

__attribute__((noreturn, noinline))
static void enter(void *entry, uintptr_t *startup) {
    // The existing freestanding _start captures this stack pointer and
    // switches to its own stack. The script exits by syscall, never returns.
    __asm__ volatile("movq %0, %%rsp\n\t"
                     "jmp *%1"
                     : : "r"(startup), "r"(entry) : "memory");
    __builtin_unreachable();
}

extern char **environ;

#define DIRECT_MAX_BYTES (256U * 1024U * 1024U)

static int direct_digits(const char *s) {
    if (!s || !*s) { return 0; }
    for (const unsigned char *p = (const unsigned char *)s; *p; ++p) {
        if (*p < '0' || *p > '9') { return 0; }
    }
    return 1;
}

static int direct_write_all(int fd, const uint8_t *p, size_t n) {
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

static uint8_t *direct_read_pipe(int fd, size_t *out_len) {
    size_t cap = 65536;
    size_t len = 0;
    uint8_t *buf = malloc(cap);
    if (!buf) { return NULL; }
    for (;;) {
        if (len == cap) {
            if (cap >= DIRECT_MAX_BYTES) {
                fprintf(stderr, "zincar: Intel JIT: compiler image exceeds %u bytes\n", DIRECT_MAX_BYTES);
                free(buf);
                return NULL;
            }
            size_t next = cap * 2;
            if (next > DIRECT_MAX_BYTES) { next = DIRECT_MAX_BYTES; }
            uint8_t *grown = realloc(buf, next);
            if (!grown) { free(buf); return NULL; }
            buf = grown;
            cap = next;
        }
        ssize_t n = read(fd, buf + len, cap - len);
        if (n < 0) {
            if (errno == EINTR) { continue; }
            free(buf);
            return NULL;
        }
        if (n == 0) { break; }
        len += (size_t)n;
    }
    *out_len = len;
    return buf;
}

static int direct_wait(pid_t pid, int report_signal) {
    int status = 0;
    for (;;) {
        pid_t w = waitpid(pid, &status, 0);
        if (w == pid) { break; }
        if (w < 0 && errno == EINTR) { continue; }
        return 1;
    }
    if (WIFEXITED(status)) { return WEXITSTATUS(status); }
    if (WIFSIGNALED(status)) {
        int sig = WTERMSIG(status);
        if (report_signal && sig != SIGINT) {
            fprintf(stderr, "zincar: JIT script terminated by signal %d\n", sig);
        }
        return 128 + sig;
    }
    return 1;
}

static int direct_run(int argc, char **argv) {
    if (argc < 7) {
        fputs("usage: jit_runner <compiler> <assembler> <source> <stdlib-arg> <source-cwd-arg> [flags...] -- [script args...]\n", stderr);
        return 2;
    }
    const char *compiler = argv[1];
    const char *assembler = argv[2];
    const char *source = argv[3];
    const char *stdlib_arg = argv[4];
    const char *cwd_arg = argv[5];
    int sep = argc;
    for (int i = 6; i < argc; ++i) {
        if (strcmp(argv[i], "--") == 0) { sep = i; break; }
    }
    int nflags = sep - 6;
    int nprog = (sep < argc) ? argc - sep - 1 : 0;

    char **cargv = calloc((size_t)nflags + 9, sizeof(char *));
    if (!cargv) { return fail("out of memory"); }
    int ci = 0;
    cargv[ci++] = (char *)compiler;
    cargv[ci++] = (char *)source;
    cargv[ci++] = (char *)"--target=macos-x86_64";
    cargv[ci++] = (char *)"--emit=macho-intel-asm";
    cargv[ci++] = (char *)stdlib_arg;
    cargv[ci++] = (char *)cwd_arg;
    for (int i = 0; i < nflags; ++i) { cargv[ci++] = argv[6 + i]; }
    cargv[ci] = NULL;

    int cpipe[2];
    if (pipe(cpipe) != 0) {
        free(cargv);
        return fail("cannot create compiler pipe");
    }
    pid_t cpid = fork();
    if (cpid < 0) {
        close(cpipe[0]); close(cpipe[1]); free(cargv);
        return fail("cannot fork compiler");
    }
    if (cpid == 0) {
        close(cpipe[0]);
        if (dup2(cpipe[1], STDOUT_FILENO) < 0) { _exit(127); }
        if (cpipe[1] != STDOUT_FILENO) { close(cpipe[1]); }
        execv(compiler, cargv);
        _exit(127);
    }
    close(cpipe[1]);
    size_t asm_len = 0;
    uint8_t *asm_blob = direct_read_pipe(cpipe[0], &asm_len);
    close(cpipe[0]);
    int rc = direct_wait(cpid, 1);
    free(cargv);
    if (rc != 0) {
        free(asm_blob);
        return rc;
    }
    if (!asm_blob) { return fail("cannot read compiler image"); }

    int inpipe[2], outpipe[2];
    if (pipe(inpipe) != 0) {
        free(asm_blob);
        return fail("cannot create assembler input pipe");
    }
    if (pipe(outpipe) != 0) {
        close(inpipe[0]); close(inpipe[1]);
        free(asm_blob);
        return fail("cannot create assembler output pipe");
    }
    pid_t writer = fork();
    if (writer < 0) {
        close(inpipe[0]); close(inpipe[1]); close(outpipe[0]); close(outpipe[1]);
        free(asm_blob);
        return fail("cannot fork assembler writer");
    }
    if (writer == 0) {
        close(inpipe[0]); close(outpipe[0]); close(outpipe[1]);
        signal(SIGPIPE, SIG_IGN);
        int ok = direct_write_all(inpipe[1], asm_blob, asm_len) == 0;
        close(inpipe[1]);
        _exit(ok ? 0 : 1);
    }
    close(inpipe[1]);
    pid_t apid = fork();
    if (apid < 0) {
        close(inpipe[0]); close(outpipe[0]); close(outpipe[1]);
        direct_wait(writer, 0);
        free(asm_blob);
        return fail("cannot fork assembler");
    }
    if (apid == 0) {
        close(outpipe[0]);
        if (dup2(inpipe[0], STDIN_FILENO) < 0) { _exit(127); }
        if (dup2(outpipe[1], STDOUT_FILENO) < 0) { _exit(127); }
        if (inpipe[0] != STDIN_FILENO) { close(inpipe[0]); }
        if (outpipe[1] != STDOUT_FILENO) { close(outpipe[1]); }
        char *aargv[4];
        aargv[0] = (char *)assembler;
        aargv[1] = (char *)"--stdin";
        aargv[2] = (char *)"--target=macos-x86_64";
        aargv[3] = NULL;
        execv(assembler, aargv);
        _exit(127);
    }
    close(inpipe[0]);
    close(outpipe[1]);
    size_t image_len = 0;
    uint8_t *image = direct_read_pipe(outpipe[0], &image_len);
    close(outpipe[0]);
    int arc = direct_wait(apid, 1);
    int wrc = direct_wait(writer, 0);
    free(asm_blob);
    if (arc != 0) {
        free(image);
        return arc;
    }
    if (wrc != 0 || !image) {
        free(image);
        return fail("assembler process failed");
    }

    size_t off = 0;
    uint8_t *mem = map_image(image, image_len, &off);
    free(image);
    if (!mem) { return fail("invalid compiler image or anonymous executable mapping refused"); }

    size_t nargs = (size_t)(1 + nprog);
    size_t envc = 0;
    while (environ[envc]) { ++envc; }
    const size_t pad = 16384 / sizeof(uintptr_t);
    uintptr_t *block = calloc(pad * 2 + nargs + envc + 3, sizeof(uintptr_t));
    if (!block) { return fail("out of memory for startup arguments"); }
    block += pad;
    block[0] = nargs;
    block[1] = (uintptr_t)source;
    for (int i = 0; i < nprog; ++i) {
        block[2 + i] = (uintptr_t)argv[sep + 1 + i];
    }
    for (size_t i = 0; i < envc; ++i) {
        block[nargs + 2 + i] = (uintptr_t)environ[i];
    }
    struct rlimit core_limit = {0, 0};
    if (setrlimit(RLIMIT_CORE, &core_limit) != 0) { return fail("cannot disable core files"); }
    enter(mem + off, block);
}

static int old_pipe_main(int argc, char **argv) {
    if (argc < 4) { return fail("expected internal pipe, length and script argv"); }
    char *tail = NULL;
    long pipe_fd = strtol(argv[1], &tail, 10);
    if (!argv[1][0] || *tail || pipe_fd < 3 || pipe_fd > INT32_MAX) {
        return fail("bad internal pipe descriptor");
    }
    unsigned long long length = strtoull(argv[2], &tail, 10);
    if (!argv[2][0] || *tail || length == 0 || length > LIMIT) {
        return fail("bad assembler image size");
    }
    uint8_t *blob = malloc((size_t)length);
    if (!blob || get_exact((int)pipe_fd, blob, (size_t)length) != 0) {
        return fail("cannot read assembled image from pipe");
    }
    close((int)pipe_fd);
    size_t off = 0;
    uint8_t *mem = map_image(blob, (size_t)length, &off);
    free(blob);
    if (!mem) { return fail("invalid compiler image or anonymous executable mapping refused"); }

    size_t nargs = (size_t)(argc - 3), envc = 0;
    while (environ[envc]) { ++envc; }
    // Leave writable space below the synthetic initial SP for platforms
    // whose syscall emulation touches the borrowed startup stack.
    const size_t pad = 16384 / sizeof(uintptr_t);
    uintptr_t *block = calloc(pad * 2 + nargs + envc + 3, sizeof(uintptr_t));
    if (!block) { return fail("out of memory for startup arguments"); }
    block += pad;
    block[0] = nargs;
    for (size_t i = 0; i < nargs; ++i) { block[1 + i] = (uintptr_t)argv[3 + i]; }
    for (size_t i = 0; i < envc; ++i) { block[nargs + 2 + i] = (uintptr_t)environ[i]; }
    struct rlimit core_limit = {0, 0};
    if (setrlimit(RLIMIT_CORE, &core_limit) != 0) { return fail("cannot disable core files"); }
    enter(mem + off, block);
}

int main(int argc, char **argv) {
    if (argc >= 4 && direct_digits(argv[1])) {
        return old_pipe_main(argc, argv);
    }
    return direct_run(argc, argv);
}
