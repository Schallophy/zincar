/* tools/jit_linux_host.c — native source-JIT execution host for Linux.
 *
 * This is the native replacement for the Python source-JIT launcher logic:
 * compile through the installed zincar1, assemble through zincar-as, seal the
 * ELF image in an anonymous memfd, validate its program headers and execute it
 * by descriptor. No checkout files, temporary files or Python runtime are
 * written or needed beyond the installed compiler, assembler and stdlib.
 */
#ifndef __linux__
#error "tools/jit_linux_host.c supports Linux only"
#endif
#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/resource.h>
#include <sys/syscall.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <time.h>
#include <unistd.h>

#ifndef MFD_CLOEXEC
#define MFD_CLOEXEC 0x0001U
#endif
#ifndef MFD_ALLOW_SEALING
#define MFD_ALLOW_SEALING 0x0002U
#endif
#ifndef MFD_NOEXEC_SEAL
#define MFD_NOEXEC_SEAL 0x0008U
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

extern char **environ;

static int host_fail(const char *detail) {
    fprintf(stderr, "zincar: %s\n", detail);
    fflush(stderr);
    return 1;
}

static int host_prepare_fail(const char *detail) {
    fprintf(stderr,
            "zincar: cannot prepare an anonymous JIT image (%s); "
            "use zincar run --native if your kernel forbids executable memfd\n",
            detail);
    fflush(stderr);
    return 1;
}

static volatile sig_atomic_t host_signal = 0;
static volatile pid_t host_child = 0;

static void host_signal_handler(int sig) {
    host_signal = sig;
    pid_t pid = host_child;
    if (pid > 0) {
        (void)kill(pid, sig);
    }
}

static int64_t host_now_ms(void) {
    struct timespec ts;
    if (clock_gettime(CLOCK_MONOTONIC, &ts) != 0) { return 0; }
    return (int64_t)ts.tv_sec * 1000 + (int64_t)(ts.tv_nsec / 1000000);
}

static void host_arm_handlers(void) {
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = host_signal_handler;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    (void)sigaction(SIGINT, &sa, NULL);
    (void)sigaction(SIGTERM, &sa, NULL);
    (void)sigaction(SIGHUP, &sa, NULL);
    host_signal = 0;
    host_child = 0;
}

/* Wait for a child while forwarding SIGINT/SIGTERM/SIGHUP. Returns shell
 * status (128+signal for a signalled child). */
static int host_wait_child(pid_t pid, int report_signal) {
    struct sigaction sa, old_int, old_term, old_hup;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = host_signal_handler;
    sigemptyset(&sa.sa_mask);
    sa.sa_flags = 0;
    sigaction(SIGINT, &sa, &old_int);
    sigaction(SIGTERM, &sa, &old_term);
    sigaction(SIGHUP, &sa, &old_hup);
    int pending = host_signal;
    host_signal = 0;
    host_child = pid;
    host_signal = pending;

    int status = 0;
    int64_t deadline = 0;
    int failed = 0;
    for (;;) {
        int flags = host_signal ? WNOHANG : 0;
        pid_t w = waitpid(pid, &status, flags);
        if (w == pid) { break; }
        if (w == 0) {
            if (deadline == 0) {
                if (host_signal != 0) { (void)kill(pid, (int)host_signal); }
                deadline = host_now_ms() + 5000;
            }
            if (host_now_ms() >= deadline) {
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
    host_child = 0;
    host_signal = 0;
    sigaction(SIGINT, &old_int, NULL);
    sigaction(SIGTERM, &old_term, NULL);
    sigaction(SIGHUP, &old_hup, NULL);
    if (failed) { return 1; }
    if (WIFEXITED(status)) { return WEXITSTATUS(status); }
    if (WIFSIGNALED(status)) {
        int sig = WTERMSIG(status);
        if (report_signal && sig != SIGINT) {
            fprintf(stderr, "zincar: JIT script terminated by signal %d\n", sig);
            fflush(stderr);
        }
        return 128 + sig;
    }
    return 1;
}

static int host_memfd(const char *name, unsigned int mode) {
    unsigned int flags = MFD_CLOEXEC | MFD_ALLOW_SEALING;
    long fd = syscall(SYS_memfd_create, name, flags | mode);
    if (fd < 0 && errno == EINVAL) {
        /* Older kernels reject MFD_NOEXEC_SEAL / MFD_EXEC; do not retry an
         * explicit executable-memfd denial that returns EPERM/ENOSYS. */
        fd = syscall(SYS_memfd_create, name, flags);
    }
    return (int)fd;
}

static int host_seal(int fd) {
    return fcntl(fd, F_ADD_SEALS, IMMUTABLE_SEALS) == 0 ? 0 : -1;
}

static int host_pread_all(int fd, unsigned char *buf, size_t len, off_t off) {
    size_t done = 0;
    while (done < len) {
        ssize_t n = pread(fd, buf + done, len - done, off + (off_t)done);
        if (n < 0) {
            if (errno == EINTR) { continue; }
            return -1;
        }
        if (n == 0) { return -1; }
        done += (size_t)n;
    }
    return 0;
}

static uint16_t host_u16(const unsigned char *p) {
    return (uint16_t)((uint16_t)p[0] | ((uint16_t)p[1] << 8));
}

static uint32_t host_u32(const unsigned char *p) {
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}

static uint64_t host_u64(const unsigned char *p) {
    uint64_t v = 0;
    for (int i = 7; i >= 0; --i) { v = (v << 8) | p[i]; }
    return v;
}

static int host_check_elf(int fd, const char *target) {
    uint16_t expected = 0;
    if (strcmp(target, "linux-x86_64") == 0) { expected = 62; }
    else if (strcmp(target, "linux-aarch64") == 0) { expected = 183; }
    else { return -1; }
    unsigned char header[64];
    if (host_pread_all(fd, header, sizeof(header), 0) != 0) { return -1; }
    if (header[0] != 0x7f || header[1] != 'E' || header[2] != 'L' ||
        header[3] != 'F' || header[4] != 2 || header[5] != 1 || header[6] != 1) {
        return -1;
    }
    uint16_t kind = host_u16(header + 16);
    uint16_t machine = host_u16(header + 18);
    uint64_t entry = host_u64(header + 24);
    uint64_t phoff = host_u64(header + 32);
    uint16_t phent = host_u16(header + 54);
    uint16_t phnum = host_u16(header + 56);
    if (kind != 2 || machine != expected || phent != 56 || phnum < 1 || phnum > 16) {
        return -1;
    }
    unsigned char table[56 * 16];
    if (host_pread_all(fd, table, (size_t)phent * phnum, (off_t)phoff) != 0) {
        return -1;
    }
    int code = 0;
    for (uint16_t i = 0; i < phnum; ++i) {
        const unsigned char *ph = table + (size_t)i * phent;
        uint32_t pkind = host_u32(ph);
        uint32_t flags = host_u32(ph + 4);
        uint64_t vaddr = host_u64(ph + 16);
        uint64_t memsz = host_u64(ph + 40);
        if ((pkind == 1 && (flags & 3U) == 3U) || pkind == 3 ||
            (pkind == 0x6474e551U && (flags & 1U) != 0)) {
            return -1;
        }
        if (pkind == 1 && (flags & 1U) != 0 && vaddr <= entry &&
            entry - vaddr < memsz) {
            code = 1;
        }
    }
    return code ? 0 : -1;
}

static void host_child_signals(void) {
    signal(SIGINT, SIG_DFL);
    signal(SIGHUP, SIG_DFL);
    signal(SIGPIPE, SIG_DFL);
    signal(SIGTERM, SIG_DFL);
#ifdef SIGXFSZ
    signal(SIGXFSZ, SIG_DFL);
#endif
}

static int host_exec_image(int fd, char **script_argv) {
    host_arm_handlers();
    pid_t pid = fork();
    if (pid < 0) {
        return host_prepare_fail(strerror(errno));
    }
    if (pid == 0) {
        struct rlimit core = {0, 0};
        (void)setrlimit(RLIMIT_CORE, &core);
        host_child_signals();
        (void)syscall(SYS_execveat, fd, "", script_argv, environ, AT_EMPTY_PATH);
        if (errno == ENOSYS) {
            char path[64];
            snprintf(path, sizeof(path), "/proc/self/fd/%d", fd);
            execve(path, script_argv, environ);
        }
        int e = errno;
        fprintf(stderr,
                "zincar: cannot execute the anonymous JIT image (%s); "
                "use zincar run --native if your kernel forbids executable memfd\n",
                strerror(e));
        fflush(stderr);
        _exit(1);
    }
    return host_wait_child(pid, 1);
}

static int host_run(const char *target, const char *compiler, const char *assembler,
                    const char *stdlib_arg, const char *cwd_arg, const char *src,
                    char **flags, int nflags, char **prog, int nprog) {
    int assembly = host_memfd("zincar-assembly", MFD_NOEXEC_SEAL);
    if (assembly < 0) {
        return host_prepare_fail(strerror(errno));
    }

    char **cargv = calloc((size_t)nflags + 10, sizeof(char *));
    if (cargv == NULL) {
        close(assembly);
        return host_fail("out of memory");
    }
    char *target_arg = malloc(strlen("--target=") + strlen(target) + 1);
    if (target_arg == NULL) {
        free(cargv);
        close(assembly);
        return host_fail("out of memory");
    }
    sprintf(target_arg, "--target=%s", target);
    int ci = 0;
    cargv[ci++] = (char *)compiler;
    cargv[ci++] = (char *)src;
    cargv[ci++] = target_arg;
    cargv[ci++] = (char *)"--emit=elf-asm";
    cargv[ci++] = (char *)stdlib_arg;
    cargv[ci++] = (char *)cwd_arg;
    for (int i = 0; i < nflags; ++i) { cargv[ci++] = flags[i]; }
    cargv[ci] = NULL;

    pid_t cpid = fork();
    if (cpid < 0) {
        int e = errno;
        free(target_arg);
        free(cargv);
        close(assembly);
        return host_prepare_fail(strerror(e));
    }
    if (cpid == 0) {
        if (dup2(assembly, STDOUT_FILENO) < 0) { _exit(127); }
        if (assembly != STDOUT_FILENO) { close(assembly); }
        execv(compiler, cargv);
        _exit(127);
    }
    int rc = host_wait_child(cpid, 0);
    free(target_arg);
    free(cargv);
    if (rc != 0) {
        close(assembly);
        return rc > 128 ? rc : (rc < 0 ? 128 - rc : rc);
    }
    if (host_seal(assembly) != 0) {
        int e = errno;
        close(assembly);
        return host_prepare_fail(strerror(e));
    }
    if (lseek(assembly, 0, SEEK_SET) < 0) {
        int e = errno;
        close(assembly);
        return host_prepare_fail(strerror(e));
    }

    int image = host_memfd("zincar-jit", MFD_EXEC);
    if (image < 0) {
        int e = errno;
        close(assembly);
        return host_prepare_fail(strerror(e));
    }
    pid_t apid = fork();
    if (apid < 0) {
        int e = errno;
        close(assembly);
        close(image);
        return host_prepare_fail(strerror(e));
    }
    if (apid == 0) {
        if (dup2(assembly, STDIN_FILENO) < 0) { _exit(127); }
        if (dup2(image, STDOUT_FILENO) < 0) { _exit(127); }
        if (assembly > STDERR_FILENO) { close(assembly); }
        if (image > STDERR_FILENO) { close(image); }
        char *aargv[4];
        char child_target[128];
        snprintf(child_target, sizeof(child_target), "--target=%s", target);
        aargv[0] = (char *)assembler;
        aargv[1] = (char *)"--stdin";
        aargv[2] = child_target;
        aargv[3] = NULL;
        execv(assembler, aargv);
        _exit(127);
    }
    close(assembly);
    rc = host_wait_child(apid, 0);
    if (rc != 0) {
        close(image);
        return rc > 128 ? rc : (rc < 0 ? 128 - rc : rc);
    }
    if (host_seal(image) != 0) {
        int e = errno;
        close(image);
        return host_prepare_fail(strerror(e));
    }
    if (host_check_elf(image, target) != 0) {
        close(image);
        return host_prepare_fail("assembler did not produce a valid standalone ELF");
    }

    char **script_argv = calloc((size_t)nprog + 2, sizeof(char *));
    if (script_argv == NULL) {
        close(image);
        return host_fail("out of memory");
    }
    script_argv[0] = (char *)src;
    for (int i = 0; i < nprog; ++i) { script_argv[i + 1] = prog[i]; }
    script_argv[nprog + 1] = NULL;

    rc = host_exec_image(image, script_argv);
    free(script_argv);
    close(image);
    return rc;
}

int main(int argc, char **argv) {
    if (argc == 4 && strcmp(argv[1], "--check-elf") == 0) {
        int fd = open(argv[3], O_RDONLY);
        if (fd < 0) {
            return host_fail(strerror(errno));
        }
        int ok = host_check_elf(fd, argv[2]);
        close(fd);
        return ok == 0 ? 0 : host_fail("invalid ELF tool image");
    }
    /* jit_linux_host TARGET COMPILER ASSEMBLER STDLIB CWD SRC [FLAGS...] -- [ARGS...] */
    if (argc < 8) {
        fprintf(stderr, "usage: jit_linux_host TARGET COMPILER ASSEMBLER STDLIB CWD SRC [FLAGS...] -- [ARGS...]\n");
        return 2;
    }
    int sep = argc;
    for (int i = 7; i < argc; ++i) {
        if (strcmp(argv[i], "--") == 0) { sep = i; break; }
    }
    int nflags = sep - 7;
    int nprog = argc - sep - (sep < argc ? 1 : 0);
    char **prog = (sep < argc) ? &argv[sep + 1] : &argv[argc];
    return host_run(argv[1], argv[2], argv[3], argv[4], argv[5], argv[6],
                    &argv[7], nflags, prog, nprog);
}
