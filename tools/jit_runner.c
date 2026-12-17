/* tools/jit_runner.c — macOS arm64 JIT execution host.
 *
 * This file is the platform layer for installed single-file `zincar run`. It does four things:
 *   1. runs the native compiler in a child process and reads the relocatable AArch64 image from a pipe;
 *   2. allocates executable memory with MAP_JIT, writes code with the JIT write-protect state open,
 *      then closes it, makes the page RX, and invalidates the instruction cache;
 *   3. resolves the compact symbol table and patches the PAGE/PAGEOFF relocations into real addresses;
 *   4. calls the script's _start entry in this process with the script's argv.
 *
 * The script runs in this process. A script crash or exits terminates only this child; the public
 * CLI waits for it and remains alive. No temporary source/object/executable/cache file is written.
 */

#define _DARWIN_C_SOURCE

#include <errno.h>
#include <inttypes.h>
#include <libkern/OSCacheControl.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/resource.h>
#include <sys/types.h>
#include <sys/wait.h>
#include <unistd.h>

#if !defined(__APPLE__) || !defined(__aarch64__)
#error "tools/jit_runner.c supports only macOS arm64 in this stage"
#endif

#define JIT_MAGIC 0x54494a5aU
#define JIT_VERSION 1U
#define JIT_MAX_BLOB (256U * 1024U * 1024U)
#define JIT_MAX_SYMS 1000000U
#define JIT_MAX_RELOCS 1000000U

/* ---------------------------------------------------------------- platform layer */

typedef struct {
    size_t map_len;
} jit_code_region;

static void *platform_alloc_code(size_t code_len, jit_code_region *region) {
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) { page = 16384; }
    size_t page_sz = (size_t)page;
    if (code_len == 0 || code_len > SIZE_MAX - page_sz) { return NULL; }
    size_t map_len = (code_len + page_sz - 1) / page_sz * page_sz;
    /* MAP_JIT is required by Apple Silicon. Start RW (not executable) so the mapping is never
     * writable and executable at the same time; commit flips it to RX after writing. */
    void *p = mmap(NULL, map_len, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANON | MAP_JIT, -1, 0);
    if (p == MAP_FAILED) { return NULL; }
    region->map_len = map_len;
    return p;
}

static int platform_begin_write(void) {
    pthread_jit_write_protect_np(0);
    return 0;
}

static int platform_end_write(void *code, const jit_code_region *region, size_t code_len) {
    /* Close the per-thread write window before execution, then make the VMA read/execute. */
    pthread_jit_write_protect_np(1);
    if (mprotect(code, region->map_len, PROT_READ | PROT_EXEC) != 0) {
        return -1;
    }
    sys_icache_invalidate(code, code_len);
    return 0;
}

static int64_t platform_call_entry(void *entry, int64_t argc, char **argv) {
    int64_t (*fn)(int64_t, char **) = (int64_t (*)(int64_t, char **))entry;
    return fn(argc, argv);
}

/* ---------------------------------------------------------------- diagnostics */

static void jit_error(const char *fmt, ...) {
    va_list ap;
    fputs("zincar: jit: ", stderr);
    va_start(ap, fmt);
    vfprintf(stderr, fmt, ap);
    va_end(ap);
    fputc('\n', stderr);
}

/* ---------------------------------------------------------------- binary reader */

typedef struct {
    const uint8_t *buf;
    size_t len;
    size_t off;
} reader;

static int read_u32(reader *r, uint32_t *out) {
    if (r->len - r->off < 4) { return -1; }
    const uint8_t *p = r->buf + r->off;
    *out = (uint32_t)p[0] | ((uint32_t)p[1] << 8) |
           ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
    r->off += 4;
    return 0;
}

static int read_u64(reader *r, uint64_t *out) {
    if (r->len - r->off < 8) { return -1; }
    const uint8_t *p = r->buf + r->off;
    uint64_t v = 0;
    for (int i = 7; i >= 0; --i) { v = (v << 8) | p[i]; }
    *out = v;
    r->off += 8;
    return 0;
}

typedef struct {
    uint32_t kind;        /* 1 code, 2 data */
    uint32_t name_len;
    uint64_t offset;
    const uint8_t *name;
} jit_symbol;

typedef struct {
    uint32_t code_off;
    uint32_t kind;        /* 1 ADRP PAGE, 2 ADD PAGEOFF */
    uint32_t sym;
} jit_reloc;

static uint8_t *read_pipe_all(int fd, size_t *out_len) {
    size_t cap = 65536;
    size_t len = 0;
    uint8_t *buf = malloc(cap);
    if (!buf) { return NULL; }
    for (;;) {
        if (len == cap) {
            if (cap >= JIT_MAX_BLOB) {
                jit_error("compiler image exceeds %u bytes", JIT_MAX_BLOB);
                free(buf);
                return NULL;
            }
            size_t next = cap * 2;
            if (next > JIT_MAX_BLOB) { next = JIT_MAX_BLOB; }
            uint8_t *nb = realloc(buf, next);
            if (!nb) { free(buf); return NULL; }
            buf = nb;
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

static int compile_image(const char *compiler, char **cargv, size_t *blob_len, uint8_t **blob_out) {
    int fds[2];
    if (pipe(fds) != 0) {
        jit_error("cannot create compiler pipe: %s", strerror(errno));
        return 1;
    }
    pid_t pid = fork();
    if (pid < 0) {
        jit_error("cannot fork compiler: %s", strerror(errno));
        close(fds[0]);
        close(fds[1]);
        return 1;
    }
    if (pid == 0) {
        close(fds[0]);
        if (dup2(fds[1], STDOUT_FILENO) < 0) { _exit(127); }
        if (fds[1] != STDOUT_FILENO) { close(fds[1]); }
        execv(compiler, cargv);
        _exit(127);
    }
    close(fds[1]);
    uint8_t *buf = read_pipe_all(fds[0], blob_len);
    close(fds[0]);
    int status = 0;
    pid_t w;
    do {
        w = waitpid(pid, &status, 0);
    } while (w < 0 && errno == EINTR);
    if (w < 0) {
        jit_error("cannot wait for compiler: %s", strerror(errno));
        free(buf);
        return 1;
    }
    if (WIFSIGNALED(status)) {
        free(buf);
        return 128 + WTERMSIG(status);
    }
    int code = WIFEXITED(status) ? WEXITSTATUS(status) : 1;
    if (code != 0) {
        free(buf);
        return code;
    }
    if (!buf) {
        jit_error("cannot read compiler image: %s", strerror(errno));
        return 1;
    }
    *blob_out = buf;
    return 0;
}

static int patch_relocations(uint8_t *code, size_t code_len, const jit_symbol *syms, size_t nsyms,
                             const jit_reloc *relocs, size_t nrelocs,
                             uintptr_t code_base, uintptr_t data_base) {
    for (size_t i = 0; i < nrelocs; ++i) {
        const jit_reloc *r = &relocs[i];
        if (r->sym >= nsyms) {
            jit_error("relocation %zu names missing symbol %u", i, r->sym);
            return -1;
        }
        if ((size_t)r->code_off > code_len || code_len - (size_t)r->code_off < 4 ||
            (r->code_off & 3U) != 0) {
            jit_error("relocation %zu has out-of-range code offset %u", i, r->code_off);
            return -1;
        }
        const jit_symbol *s = &syms[r->sym];
        if (s->kind != 1 && s->kind != 2) {
            jit_error("symbol %u has invalid kind %u", r->sym, s->kind);
            return -1;
        }
        uintptr_t target = s->kind == 1 ? code_base + (uintptr_t)s->offset
                                        : data_base + (uintptr_t)s->offset;
        uintptr_t pc = code_base + (uintptr_t)r->code_off;
        uint32_t word = 0;
        memcpy(&word, code + r->code_off, 4);
        if (r->kind == 1) {
            if ((word & 0x9F000000U) != 0x90000000U) {
                jit_error("relocation %zu expected ADRP, got 0x%08x", i, word);
                return -1;
            }
            int64_t pages = (int64_t)(target >> 12) - (int64_t)(pc >> 12);
            if (pages < -(1LL << 20) || pages > ((1LL << 20) - 1)) {
                jit_error("ADRP relocation %zu is out of +/-4 GiB range", i);
                return -1;
            }
            uint32_t d = (uint32_t)(pages & 0x1FFFFF);
            word &= ~((3U << 29) | (0x7FFFFU << 5));
            word |= (d & 3U) << 29;
            word |= ((d >> 2) & 0x7FFFFU) << 5;
        } else if (r->kind == 2) {
            if ((word & 0xFF800000U) != 0x91000000U) {
                jit_error("relocation %zu expected ADD immediate, got 0x%08x", i, word);
                return -1;
            }
            word &= ~(0xFFFU << 10);
            word |= (uint32_t)((target & 0xFFFU) << 10);
        } else {
            jit_error("relocation %zu has unknown kind %u", i, r->kind);
            return -1;
        }
        memcpy(code + r->code_off, &word, 4);
    }
    return 0;
}

/* ---------------------------------------------------------------- main */

static int usage(void) {
    fputs("usage: jit_runner <compiler> <source> <stdlib-arg> <source-cwd-arg> [compiler flags...] -- [script args...]\n", stderr);
    return 2;
}

int main(int argc, char **argv) {
    if (argc < 6) { return usage(); }
    const char *compiler = argv[1];
    const char *source = argv[2];
    const char *stdlib_arg = argv[3];
    const char *cwd_arg = argv[4];
    int sep = argc;
    for (int i = 5; i < argc; ++i) {
        if (strcmp(argv[i], "--") == 0) { sep = i; break; }
    }
    int nflags = sep - 5;
    int nscript = argc - sep - 1;

    size_t cargv_cap = (size_t)nflags + 8;
    char **cargv = calloc(cargv_cap, sizeof(char *));
    if (!cargv) { jit_error("out of memory"); return 1; }
    int ci = 0;
    cargv[ci++] = (char *)compiler;
    cargv[ci++] = (char *)source;
    cargv[ci++] = (char *)"--target=macos-aarch64";
    cargv[ci++] = (char *)"--emit=jit";
    cargv[ci++] = (char *)stdlib_arg;
    cargv[ci++] = (char *)cwd_arg;
    for (int i = 0; i < nflags; ++i) { cargv[ci++] = argv[5 + i]; }
    cargv[ci] = NULL;

    size_t blob_len = 0;
    uint8_t *blob = NULL;
    int rc = compile_image(compiler, cargv, &blob_len, &blob);
    free(cargv);
    if (rc != 0) { return rc; }

    reader r = { blob, blob_len, 0 };
    uint32_t magic = 0, version = 0;
    uint64_t code_len = 0, data_len = 0, nsyms64 = 0, nrelocs64 = 0;
    if (read_u32(&r, &magic) != 0 || read_u32(&r, &version) != 0 ||
        read_u64(&r, &code_len) != 0 || read_u64(&r, &data_len) != 0 ||
        read_u64(&r, &nsyms64) != 0 || read_u64(&r, &nrelocs64) != 0) {
        jit_error("truncated compiler image header");
        free(blob);
        return 1;
    }
    if (magic != JIT_MAGIC || version != JIT_VERSION) {
        jit_error("bad compiler image magic/version");
        free(blob);
        return 1;
    }
    if (code_len == 0 || code_len > JIT_MAX_BLOB || data_len > JIT_MAX_BLOB ||
        nsyms64 > JIT_MAX_SYMS || nrelocs64 > JIT_MAX_RELOCS) {
        jit_error("compiler image lengths/counts are out of range");
        free(blob);
        return 1;
    }
    size_t nsyms = (size_t)nsyms64;
    size_t nrelocs = (size_t)nrelocs64;
    if (r.len - r.off < (size_t)code_len ||
        r.len - r.off - (size_t)code_len < (size_t)data_len) {
        jit_error("truncated compiler image code/data");
        free(blob);
        return 1;
    }
    const uint8_t *code_src = blob + r.off;
    r.off += (size_t)code_len;
    const uint8_t *data_src = blob + r.off;
    r.off += (size_t)data_len;

    jit_symbol *syms = calloc(nsyms ? nsyms : 1, sizeof(jit_symbol));
    jit_reloc *relocs = calloc(nrelocs ? nrelocs : 1, sizeof(jit_reloc));
    if (!syms || !relocs) {
        jit_error("out of memory");
        free(syms);
        free(relocs);
        free(blob);
        return 1;
    }
    for (size_t i = 0; i < nsyms; ++i) {
        uint32_t kind = 0, nlen = 0;
        uint64_t off = 0;
        if (read_u32(&r, &kind) != 0 || read_u32(&r, &nlen) != 0 || read_u64(&r, &off) != 0) {
            jit_error("truncated compiler image symbols");
            goto bad_image;
        }
        if (r.len - r.off < (size_t)nlen) {
            jit_error("truncated compiler image symbol name");
            goto bad_image;
        }
        syms[i].kind = kind;
        syms[i].name_len = nlen;
        syms[i].offset = off;
        syms[i].name = r.buf + r.off;
        r.off += (size_t)nlen;
    }
    for (size_t i = 0; i < nrelocs; ++i) {
        uint32_t a = 0, b = 0, c = 0, d = 0;
        if (read_u32(&r, &a) != 0 || read_u32(&r, &b) != 0 ||
            read_u32(&r, &c) != 0 || read_u32(&r, &d) != 0) {
            jit_error("truncated compiler image relocations");
            goto bad_image;
        }
        relocs[i].code_off = a;
        relocs[i].kind = b;
        relocs[i].sym = c;
    }

    int entry_index = -1;
    for (size_t i = 0; i < nsyms; ++i) {
        if (syms[i].kind == 1 && syms[i].name_len == 6 &&
            memcmp(syms[i].name, "_start", 6) == 0) {
            entry_index = (int)i;
            break;
        }
    }
    if (entry_index < 0 || syms[entry_index].offset > code_len - 4) {
        jit_error("compiler image has no valid _start entry");
        goto bad_image;
    }

    jit_code_region code_region = { 0 };
    uint8_t *code_mem = platform_alloc_code((size_t)code_len, &code_region);
    if (!code_mem) {
        jit_error("mmap MAP_JIT failed: %s", strerror(errno));
        goto bad_image;
    }
    long page = sysconf(_SC_PAGESIZE);
    if (page <= 0) { page = 16384; }
    size_t page_sz = (size_t)page;
    size_t data_map_len = data_len > 0 ? ((size_t)data_len + page_sz - 1) / page_sz * page_sz : 0;
    uint8_t *data_mem = NULL;
    if (data_map_len > 0) {
        void *dp = mmap(NULL, data_map_len, PROT_READ | PROT_WRITE,
                        MAP_PRIVATE | MAP_ANON, -1, 0);
        if (dp == MAP_FAILED) {
            jit_error("data mmap failed: %s", strerror(errno));
            munmap(code_mem, code_region.map_len);
            goto bad_image;
        }
        data_mem = (uint8_t *)dp;
    }

    platform_begin_write();
    memcpy(code_mem, code_src, (size_t)code_len);
    if (data_len > 0) { memcpy(data_mem, data_src, (size_t)data_len); }
    if (patch_relocations(code_mem, (size_t)code_len, syms, nsyms, relocs, nrelocs,
                          (uintptr_t)code_mem, (uintptr_t)data_mem) != 0) {
        munmap(code_mem, code_region.map_len);
        if (data_mem) { munmap(data_mem, data_map_len); }
        goto bad_image;
    }
    if (platform_end_write(code_mem, &code_region, (size_t)code_len) != 0) {
        jit_error("mprotect RX failed: %s", strerror(errno));
        munmap(code_mem, code_region.map_len);
        if (data_mem) { munmap(data_mem, data_map_len); }
        goto bad_image;
    }

    /* Build the Darwin startup block: [_start expects (argc in x0, x1 = argv0 with argc at argv-8)]. */
    size_t script_argc = (size_t)(1 + nscript);
    char **block = calloc(script_argc + 2, sizeof(char *));
    if (!block) {
        jit_error("out of memory");
        munmap(code_mem, code_region.map_len);
        if (data_mem) { munmap(data_mem, data_map_len); }
        goto bad_image;
    }
    block[0] = (char *)(uintptr_t)script_argc;
    block[1] = (char *)source;
    for (int i = 0; i < nscript; ++i) { block[2 + i] = argv[sep + 1 + i]; }
    block[script_argc + 1] = NULL;

    /* A crashing script should not leave core files behind. */
    struct rlimit core_limit = { 0, 0 };
    setrlimit(RLIMIT_CORE, &core_limit);

    uintptr_t entry_addr = (uintptr_t)code_mem + (uintptr_t)syms[entry_index].offset;
    void *entry = (void *)entry_addr;
    platform_call_entry(entry, (int64_t)script_argc, &block[1]);
    return 0;

bad_image:
    free(syms);
    free(relocs);
    free(blob);
    return 1;
}
