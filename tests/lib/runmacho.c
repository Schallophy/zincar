// runmacho — map a static Mach-O produced by zincar into the current process and jump into it to execute.
//
// macOS does a first-exec scan for **every executable with a new inode** (~0.3s each).
// In tests nearly every case produces a new binary, and this cost dominates. This loader does not
// go through exec: read the file -> mmap at a fixed address -> mprotect(RX) -> fork -> jump to entry.
// The kernel scans only the loader itself, once.
//
// It targets only this project's products: a single __TEXT + __LINKEDIT, LC_MAIN, no dyld, no relocations.
// Data references in the code are adrp/add (PC-relative), so moving the whole block to 0x400000000 is correct.
//
// Usage: runmacho <file> [args...]
// Exit codes: pass through a normal exit; 128+signo if killed by a signal; 125/126 for loader errors.
#include <errno.h>
#include <fcntl.h>
#include <libkern/OSCacheControl.h>
#include <mach-o/loader.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/mman.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

// 16 GiB: avoid the loader itself (4 GiB), the main-thread stack (~6 GiB) and the system reserved region.
#define MAPBASE 0x400000000ULL

static int map_seg(uint64_t addr, uint64_t size, const uint8_t *src, size_t n, int prot) {
    const uint64_t pg = 0x4000;
    uint64_t len = (size + pg - 1) & ~(pg - 1);
    if (!len) return 0;
    void *p = mmap((void *)addr, len, PROT_READ | PROT_WRITE,
                   MAP_PRIVATE | MAP_ANON | MAP_FIXED, -1, 0);
    if (p == MAP_FAILED) return -1;
    if (n) memcpy(p, src, n);
    if (mprotect(p, len, prot) != 0) return -1;
    return 0;
}

// x0=entry x1=sp x2=argc x3=argv x4=envp
__attribute__((naked)) static void jump(uint64_t entry, uint64_t sp, uint64_t argc,
                                        uint64_t argv, uint64_t envp) {
    __asm__ volatile(
        "mov x10, x1\n"
        "mov x9, x0\n"
        "mov x0, x2\n"
        "mov x1, x3\n"
        "mov x2, x4\n"
        "mov x3, xzr\n"
        "mov sp, x10\n"
        "br x9\n");
}

int main(int argc, char **argv) {
    if (argc < 2) {
        fprintf(stderr, "usage: runmacho <file> [args...]\n");
        return 2;
    }
    int fd = open(argv[1], O_RDONLY);
    if (fd < 0) { perror("runmacho: open"); return 2; }
    struct stat st;
    if (fstat(fd, &st) != 0 || st.st_size < (off_t)sizeof(struct mach_header_64)) {
        fprintf(stderr, "runmacho: bad file\n");
        return 2;
    }
    uint8_t *buf = malloc((size_t)st.st_size);
    if (!buf) { fprintf(stderr, "runmacho: oom\n"); return 2; }
    ssize_t got = 0;
    while (got < st.st_size) {
        ssize_t n = read(fd, buf + got, (size_t)st.st_size - (size_t)got);
        if (n <= 0) { fprintf(stderr, "runmacho: read\n"); return 2; }
        got += n;
    }
    close(fd);

    struct mach_header_64 *mh = (struct mach_header_64 *)buf;
    if (mh->magic != MH_MAGIC_64) { fprintf(stderr, "runmacho: not mach-o 64\n"); return 2; }

    struct load_command *lc = (struct load_command *)(buf + sizeof(*mh));
    uint64_t text_vmaddr = 0, text_fileoff = 0, text_vmsize = 0;
    for (uint32_t i = 0; i < mh->ncmds; i++) {
        if (lc->cmd == LC_SEGMENT_64) {
            struct segment_command_64 *s = (struct segment_command_64 *)lc;
            if (s->filesize && text_vmaddr == 0) {
                text_vmaddr = s->vmaddr;
                text_fileoff = s->fileoff;
                text_vmsize = s->vmsize;
            }
        }
        lc = (struct load_command *)((uint8_t *)lc + lc->cmdsize);
    }
    if (!text_vmaddr) { fprintf(stderr, "runmacho: no segment\n"); return 2; }

    uint64_t entry = 0;
    lc = (struct load_command *)(buf + sizeof(*mh));
    for (uint32_t i = 0; i < mh->ncmds; i++) {
        if (lc->cmd == LC_SEGMENT_64) {
            struct segment_command_64 *s = (struct segment_command_64 *)lc;
            if (s->filesize) {
                int prot = (s->initprot & VM_PROT_EXECUTE)
                               ? PROT_READ | PROT_EXEC
                               : PROT_READ | PROT_WRITE;
                uint64_t at = MAPBASE + (s->vmaddr - text_vmaddr);
                if (map_seg(at, s->vmsize, buf + s->fileoff, s->filesize, prot) != 0) {
                    perror("runmacho: mmap/mprotect");
                    return 125;
                }
            }
        } else if (lc->cmd == LC_MAIN) {
            struct entry_point_command *e = (struct entry_point_command *)lc;
            entry = MAPBASE + (e->entryoff - text_fileoff);
        }
        lc = (struct load_command *)((uint8_t *)lc + lc->cmdsize);
    }
    if (!entry) { fprintf(stderr, "runmacho: no LC_MAIN\n"); return 2; }
    sys_icache_invalidate((void *)MAPBASE, (size_t)text_vmsize);

    pid_t pid = fork();
    if (pid < 0) { perror("runmacho: fork"); return 125; }
    if (pid == 0) {
        const size_t stksz = 1 << 20;
        uint8_t *stk = mmap(NULL, stksz, PROT_READ | PROT_WRITE,
                            MAP_PRIVATE | MAP_ANON, -1, 0);
        if (stk == MAP_FAILED) _exit(125);
        uint64_t top = ((uint64_t)stk + stksz) & ~15ULL;
        uint64_t *sp = (uint64_t *)top;
        int n = argc - 1;

        // [argc][argv0..argvN-1][NULL][env NULL][apple]
        *--sp = 0;
        *--sp = 0;
        *--sp = 0;
        for (int i = n; i >= 1; i--) *--sp = (uint64_t)argv[i];
        *--sp = (uint64_t)n;

        jump(entry, (uint64_t)sp, (uint64_t)n, (uint64_t)(sp + 1),
             (uint64_t)(sp + 1 + n + 1));
        _exit(127);
    }

    int status = 0;
    while (waitpid(pid, &status, 0) < 0) {
        if (errno != EINTR) { perror("runmacho: waitpid"); return 125; }
    }
    if (WIFEXITED(status)) return WEXITSTATUS(status);
    if (WIFSIGNALED(status)) return 128 + WTERMSIG(status);
    return 125;
}
