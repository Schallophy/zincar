/* tools/native_driver_host_windows.c — Windows x64 host for the standalone driver.
 *
 * Links the COFF C-ABI object built from tools/native_driver_windows_cabi.zcr
 * (the live compiler, assembler and embedded stdlib providers) and implements
 * build, check and single-file in-memory run without Python, Clang, a checkout,
 * helper executables, cache files or temporary files at runtime:
 *
 *   - compiler and assembler run on a large-reserve worker thread and reach
 *     the host through the explicit zc_host_* runtime bridge below;
 *   - `build`/`check` capture compiler assembly/IR and assembler PE bytes in
 *     memory, publishing only the requested output file on success;
 *   - `run` assembles the script PE in memory, validates the small Zincar PE
 *     layout, resolves its whitelisted Win32 imports, maps code RX and data RW
 *     and enters the script on its reserved stack in the driver process.
 *
 * The source is compiled with Clang at driver-build time (Windows SDK headers).
 * Runtime uses only Windows system DLLs; the PE has no runtime toolchain
 * dependency. See docs/native-distribution-plan.md.
 */
#ifndef _WIN32_WINNT
#define _WIN32_WINNT 0x0602
#endif
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <fcntl.h>
#include <io.h>
#include <limits.h>
#include <setjmp.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <wchar.h>

#define ND_TARGET_STR "--target=windows-x86_64"
#define ND_EMIT_STR "--emit=coff-asm"
#define ND_HOST_TARGET "windows-x86_64"
#define ND_STACK_RESERVE_BYTES (1024ULL * 1024ULL * 1024ULL)
#define ND_IMAGE_CAP (64U * 1024U * 1024U)
#define ND_PAGE_BYTES 4096U
#define ND_CMD_CAP 32767U

/* The linked Zincar C-ABI COFF object. */
extern int64_t zc_compiler_main(int64_t h, int64_t sp, int64_t unused);
extern int64_t zc_assembler_main(int64_t h, int64_t sp, int64_t unused);
extern int64_t zc_fmt_main(int64_t h, int64_t sp, int64_t unused);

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
    fprintf(out, "       zincar fmt [--check|--write|--diff] [--backup] [--eol=auto|lf|crlf] [PATH...]\n");
    fprintf(out, "       --module-source PATH        register an explicit local module source\n");
    fprintf(out, "       --stack=NMiB|compiler|auto   native stack reserve\n");
    fprintf(out, "       --stack-guard                bound user program stack use\n");
    fprintf(out, "       --stdlib-root=PATH           debug: use filesystem stdlib instead of embedded std\n");
    fflush(out);
    return success ? 0 : 2;
}

/* ---------------------------------------------------------------- conversions */

static char *nd_utf8_from_wide(const wchar_t *w) {
    if (w == NULL) { return NULL; }
    int n = WideCharToMultiByte(CP_UTF8, 0, w, -1, NULL, 0, NULL, NULL);
    if (n <= 0) { return NULL; }
    char *s = (char *)malloc((size_t)n);
    if (s == NULL) { return NULL; }
    if (WideCharToMultiByte(CP_UTF8, 0, w, -1, s, n, NULL, NULL) <= 0) {
        free(s);
        return NULL;
    }
    return s;
}

static wchar_t *nd_wide_from_utf8(const char *s) {
    if (s == NULL) { return NULL; }
    int n = MultiByteToWideChar(CP_UTF8, 0, s, -1, NULL, 0);
    if (n <= 0) { return NULL; }
    wchar_t *w = (wchar_t *)malloc((size_t)n * sizeof(wchar_t));
    if (w == NULL) { return NULL; }
    if (MultiByteToWideChar(CP_UTF8, 0, s, -1, w, n) <= 0) {
        free(w);
        return NULL;
    }
    return w;
}

static char *nd_getcwd_utf8(void) {
    DWORD need = GetCurrentDirectoryW(0, NULL);
    if (need == 0) { return NULL; }
    wchar_t *w = (wchar_t *)malloc((size_t)need * sizeof(wchar_t));
    if (w == NULL) { return NULL; }
    DWORD got = GetCurrentDirectoryW(need, w);
    if (got == 0 || got >= need) {
        free(w);
        return NULL;
    }
    char *s = nd_utf8_from_wide(w);
    free(w);
    return s;
}

static char *nd_cat3(const char *a, const char *b, const char *c) {
    size_t na = strlen(a), nb = strlen(b), nc = c ? strlen(c) : 0;
    char *out = (char *)malloc(na + nb + nc + 1);
    if (out == NULL) { return NULL; }
    memcpy(out, a, na);
    memcpy(out + na, b, nb);
    if (nc != 0) { memcpy(out + na + nb, c, nc); }
    out[na + nb + nc] = '\0';
    return out;
}

static int64_t nd_win_errno(DWORD e) {
    switch (e) {
        case ERROR_FILE_NOT_FOUND:
        case ERROR_PATH_NOT_FOUND:
            return -2;
        case ERROR_ACCESS_DENIED:
            return -13;
        case ERROR_INVALID_HANDLE:
            return -9;
        case ERROR_ALREADY_EXISTS:
        case ERROR_FILE_EXISTS:
            return -17;
        case ERROR_INVALID_PARAMETER:
            return -22;
        case ERROR_NOT_ENOUGH_MEMORY:
        case ERROR_OUTOFMEMORY:
            return -12;
        default:
            return -5;
    }
}

/* ---------------------------------------------------------------- buffers */

typedef struct {
    unsigned char *data;
    size_t len;
    size_t cap;
} nd_buf;

static int nd_buf_append(nd_buf *b, const unsigned char *p, size_t n) {
    if (n == 0) { return 0; }
    if (b->len > SIZE_MAX - n) { return -1; }
    size_t need = b->len + n;
    if (need > (size_t)ND_IMAGE_CAP) { return -1; }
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

/* ---------------------------------------------------------------- host runtime bridge
 *
 * These zc_host_* functions are the only runtime symbols referenced by the
 * hosted Windows C-ABI object built with --c-host-runtime. They use the Win64
 * C calling convention and the process errno convention used by the source
 * language syscalls (0/nonnegative success, negative errno failure; file
 * descriptors are native HANDLE values for fd > 2).
 */

static nd_buf g_capture;
static int g_capture_output = 0;
static const unsigned char *g_stdin_data = NULL;
static size_t g_stdin_len = 0;
static size_t g_stdin_pos = 0;
static int g_capture_stdin = 0;
static int g_exit_armed = 0;
static jmp_buf g_exit_jmp;
static int64_t g_exit_code = 0;

static int64_t nd_write_handle(HANDLE h, const unsigned char *p, size_t n) {
    if (h == NULL || h == INVALID_HANDLE_VALUE) { return -9; }
    size_t done = 0;
    while (done < n) {
        size_t left = n - done;
        DWORD chunk = left > 1073741824U ? 1073741824U : (DWORD)left;
        DWORD wrote = 0;
        if (!WriteFile(h, p + done, chunk, &wrote, NULL)) {
            return nd_win_errno(GetLastError());
        }
        if (wrote == 0) { return -5; }
        done += wrote;
    }
    return (int64_t)n;
}

int64_t zc_host_write(int64_t fd, int64_t p, int64_t n) {
    if (fd < 0) { return -9; }
    if (n < 0 || n > 4294967295LL) { return -22; }
    if (p == 0 && n != 0) { return -14; }
    const unsigned char *buf = (const unsigned char *)(uintptr_t)p;
    if (fd == 1 && g_capture_output) {
        if (nd_buf_append(&g_capture, buf, (size_t)n) != 0) { return -12; }
        return n;
    }
    HANDLE h;
    if (fd <= 2) {
        h = GetStdHandle(fd == 0 ? STD_INPUT_HANDLE :
                         (fd == 1 ? STD_OUTPUT_HANDLE : STD_ERROR_HANDLE));
    } else {
        h = (HANDLE)(uintptr_t)fd;
    }
    return nd_write_handle(h, buf, (size_t)n);
}

int64_t zc_host_read(int64_t fd, int64_t p, int64_t n) {
    if (fd < 0) { return -9; }
    if (n < 0 || n > 4294967295LL) { return -22; }
    if (p == 0 && n != 0) { return -14; }
    unsigned char *buf = (unsigned char *)(uintptr_t)p;
    if (fd == 0 && g_capture_stdin) {
        size_t avail = g_stdin_len - g_stdin_pos;
        size_t take = (size_t)n < avail ? (size_t)n : avail;
        if (take != 0) { memcpy(buf, g_stdin_data + g_stdin_pos, take); }
        g_stdin_pos += take;
        return (int64_t)take;
    }
    HANDLE h;
    if (fd <= 2) {
        h = GetStdHandle(fd == 0 ? STD_INPUT_HANDLE :
                         (fd == 1 ? STD_OUTPUT_HANDLE : STD_ERROR_HANDLE));
    } else {
        h = (HANDLE)(uintptr_t)fd;
    }
    if (h == NULL || h == INVALID_HANDLE_VALUE) { return -9; }
    DWORD got = 0;
    if (!ReadFile(h, buf, (DWORD)n, &got, NULL)) {
        DWORD e = GetLastError();
        if (e == ERROR_BROKEN_PIPE || e == ERROR_HANDLE_EOF) { return 0; }
        return nd_win_errno(e);
    }
    return (int64_t)got;
}

static int64_t nd_open_common(const char *path, DWORD access, DWORD disposition) {
    if (path == NULL) { return -22; }
    wchar_t *w = nd_wide_from_utf8(path);
    if (w == NULL) { return -22; }
    HANDLE h = CreateFileW(w, access, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           NULL, disposition, FILE_ATTRIBUTE_NORMAL, NULL);
    DWORD e = GetLastError();
    free(w);
    if (h == INVALID_HANDLE_VALUE) { return nd_win_errno(e); }
    return (int64_t)(uintptr_t)h;
}

int64_t zc_host_open(int64_t path, int64_t flags) {
    if (path == 0) { return -22; }
    DWORD access;
    if (flags == 0) { access = GENERIC_READ; }
    else if (flags == 1) { access = GENERIC_WRITE; }
    else if (flags == 2) { access = GENERIC_READ | GENERIC_WRITE; }
    else { return -22; }
    return nd_open_common((const char *)(uintptr_t)path, access, OPEN_EXISTING);
}

int64_t zc_host_create(int64_t path, int64_t mode) {
    (void)mode;
    if (path == 0) { return -22; }
    return nd_open_common((const char *)(uintptr_t)path, GENERIC_WRITE, CREATE_ALWAYS);
}

int64_t zc_host_create_exclusive(int64_t path, int64_t mode) {
    (void)mode;
    if (path == 0) { return -22; }
    return nd_open_common((const char *)(uintptr_t)path, GENERIC_WRITE, CREATE_NEW);
}

int64_t zc_host_chmod(int64_t path, int64_t mode) {
    (void)mode;
    return path == 0 ? -22 : 0;
}

int64_t zc_host_access(int64_t path, int64_t mode) {
    (void)mode;
    if (path == 0) { return -22; }
    wchar_t *w = nd_wide_from_utf8((const char *)(uintptr_t)path);
    if (w == NULL) { return -22; }
    DWORD attrs = GetFileAttributesW(w);
    DWORD e = GetLastError();
    free(w);
    if (attrs == INVALID_FILE_ATTRIBUTES) { return nd_win_errno(e); }
    return 0;
}

int64_t zc_host_open_append(int64_t path, int64_t mode) {
    (void)mode;
    if (path == 0) { return -22; }
    wchar_t *w = nd_wide_from_utf8((const char *)(uintptr_t)path);
    if (w == NULL) { return -22; }
    HANDLE h = CreateFileW(w, FILE_APPEND_DATA,
                           FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                           NULL, OPEN_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
    DWORD e = GetLastError();
    free(w);
    if (h == INVALID_HANDLE_VALUE) { return nd_win_errno(e); }
    return (int64_t)(uintptr_t)h;
}

#define ND_DIR_FD_BASE 0x7fff0000
#define ND_DIR_MAX 16

typedef struct {
    unsigned char *data;
    size_t len;
    size_t pos;
    int used;
} nd_dir;

static nd_dir nd_dirs[ND_DIR_MAX];

static int nd_dir_index(int64_t fd) {
    if (fd < ND_DIR_FD_BASE || fd >= ND_DIR_FD_BASE + ND_DIR_MAX) { return -1; }
    return (int)(fd - ND_DIR_FD_BASE);
}

int64_t zc_host_close(int64_t fd) {
    if (fd < 0) { return -9; }
    int di = nd_dir_index(fd);
    if (di >= 0) {
        if (!nd_dirs[di].used) { return -9; }
        free(nd_dirs[di].data);
        nd_dirs[di].data = NULL;
        nd_dirs[di].len = 0;
        nd_dirs[di].pos = 0;
        nd_dirs[di].used = 0;
        return 0;
    }
    if (fd <= 2) { return 0; }
    if (!CloseHandle((HANDLE)(uintptr_t)fd)) { return nd_win_errno(GetLastError()); }
    return 0;
}

int64_t zc_host_stat(int64_t path, int64_t out) {
    if (path == 0 || out == 0) { return -22; }
    wchar_t *w = nd_wide_from_utf8((const char *)(uintptr_t)path);
    if (w == NULL) { return -22; }
    WIN32_FILE_ATTRIBUTE_DATA data;
    if (!GetFileAttributesExW(w, GetFileExInfoStandard, &data)) {
        DWORD e = GetLastError();
        free(w);
        return nd_win_errno(e);
    }
    free(w);
    int64_t *o = (int64_t *)(uintptr_t)out;
    o[0] = (data.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) ? 16877 : 33188;
    uint64_t size = ((uint64_t)data.nFileSizeHigh << 32) | (uint64_t)data.nFileSizeLow;
    o[1] = (int64_t)size;
    uint64_t ticks = ((uint64_t)data.ftLastWriteTime.dwHighDateTime << 32) |
                     (uint64_t)data.ftLastWriteTime.dwLowDateTime;
    const int64_t epoch = 116444736000000000LL;
    int64_t delta = (int64_t)ticks - epoch;
    int64_t sec = delta / 10000000LL;
    int64_t rem = delta % 10000000LL;
    if (rem < 0) {
        sec -= 1;
        rem += 10000000LL;
    }
    o[2] = sec;
    o[3] = rem * 100;
    return 0;
}

int64_t zc_host_unlink(int64_t path) {
    if (path == 0) { return -22; }
    wchar_t *w = nd_wide_from_utf8((const char *)(uintptr_t)path);
    if (w == NULL) { return -22; }
    BOOL ok = DeleteFileW(w);
    DWORD e = GetLastError();
    free(w);
    if (!ok) { return nd_win_errno(e); }
    return 0;
}

int64_t zc_host_mkdir(int64_t path, int64_t mode) {
    (void)mode;
    if (path == 0) { return -22; }
    wchar_t *w = nd_wide_from_utf8((const char *)(uintptr_t)path);
    if (w == NULL) { return -22; }
    BOOL ok = CreateDirectoryW(w, NULL);
    DWORD e = GetLastError();
    free(w);
    if (!ok) { return nd_win_errno(e); }
    return 0;
}

int64_t zc_host_chdir(int64_t path) {
    if (path == 0) { return -22; }
    wchar_t *w = nd_wide_from_utf8((const char *)(uintptr_t)path);
    if (w == NULL) { return -22; }
    BOOL ok = SetCurrentDirectoryW(w);
    DWORD e = GetLastError();
    free(w);
    if (!ok) { return nd_win_errno(e); }
    return 0;
}

int64_t zc_host_getcwd(int64_t buf, int64_t cap) {
    if (buf == 0) { return -14; }
    if (cap < 1024) { return -34; }
    char *cwd = nd_getcwd_utf8();
    if (cwd == NULL) { return -5; }
    size_t n = strlen(cwd);
    if (n + 1 > (size_t)cap) {
        free(cwd);
        return -34;
    }
    memcpy((char *)(uintptr_t)buf, cwd, n + 1);
    free(cwd);
    return 0;
}

int64_t zc_host_rename(int64_t from, int64_t to) {
    if (from == 0 || to == 0) { return -22; }
    wchar_t *a = nd_wide_from_utf8((const char *)(uintptr_t)from);
    wchar_t *b = nd_wide_from_utf8((const char *)(uintptr_t)to);
    if (a == NULL || b == NULL) { free(a); free(b); return -22; }
    BOOL ok = MoveFileExW(a, b, MOVEFILE_REPLACE_EXISTING);
    DWORD e = GetLastError();
    free(a);
    free(b);
    if (!ok) { return nd_win_errno(e); }
    return 0;
}

int64_t zc_host_mem_alloc(int64_t n) {
    if (n <= 0) { return -22; }
    void *p = VirtualAlloc(NULL, (SIZE_T)n, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
    if (p == NULL) { return -12; }
    return (int64_t)(uintptr_t)p;
}

int64_t zc_host_mem_free(int64_t p, int64_t n) {
    (void)n;
    if (p == 0) { return -22; }
    if (!VirtualFree((void *)(uintptr_t)p, 0, MEM_RELEASE)) { return -22; }
    return 0;
}

int64_t zc_host_getpid(void) {
    return (int64_t)(uint32_t)GetCurrentProcessId();
}

int64_t zc_host_exit(int64_t code) {
    g_exit_code = code & 255;
    if (g_exit_armed) {
        g_exit_armed = 0;
        longjmp(g_exit_jmp, 1);
    }
    ExitProcess((UINT)code);
    return 0;
}

int64_t zc_host_monotonic_ns(void) {
    LARGE_INTEGER freq, count;
    if (!QueryPerformanceFrequency(&freq) || freq.QuadPart <= 0 ||
        !QueryPerformanceCounter(&count)) {
        return -5;
    }
    uint64_t f = (uint64_t)freq.QuadPart;
    uint64_t c = (uint64_t)count.QuadPart;
    uint64_t q = c / f;
    uint64_t r = c % f;
    return (int64_t)(q * 1000000000ULL + (r * 1000000000ULL) / f);
}

int64_t zc_host_realtime(int64_t out) {
    if (out == 0) { return -14; }
    FILETIME ft;
    GetSystemTimePreciseAsFileTime(&ft);
    uint64_t v = ((uint64_t)ft.dwHighDateTime << 32) | (uint64_t)ft.dwLowDateTime;
    memcpy((void *)(uintptr_t)out, &v, sizeof(v));
    return 8;
}

int64_t zc_host_sleep_ms(int64_t ms) {
    if (ms < 1 || ms > 60000) { return -22; }
    Sleep((DWORD)ms);
    return 0;
}

/* Directory iteration is used by the embedded formatter. Records use the
 * same packed [namelen][type][name][NUL] format as POSIX getdents. */
int64_t zc_host_open_dir(int64_t path, int64_t mode) {
    (void)mode;
    if (path == 0) { return -22; }
    wchar_t *base = nd_wide_from_utf8((const char *)(uintptr_t)path);
    if (base == NULL) { return -22; }
    size_t blen = wcslen(base);
    wchar_t *pattern = (wchar_t *)malloc((blen + 3) * sizeof(wchar_t));
    if (pattern == NULL) { free(base); return -12; }
    memcpy(pattern, base, blen * sizeof(wchar_t));
    pattern[blen] = L'\\';
    pattern[blen + 1] = L'*';
    pattern[blen + 2] = 0;
    free(base);
    WIN32_FIND_DATAW entry;
    HANDLE find = FindFirstFileW(pattern, &entry);
    DWORD first_err = GetLastError();
    free(pattern);
    if (find == INVALID_HANDLE_VALUE) { return nd_win_errno(first_err); }
    int slot = -1;
    for (int i = 0; i < ND_DIR_MAX; ++i) {
        if (!nd_dirs[i].used) { slot = i; break; }
    }
    if (slot < 0) { FindClose(find); return -24; }
    nd_buf packed = {0};
    int failed = 0;
    for (;;) {
        if (wcscmp(entry.cFileName, L".") != 0 && wcscmp(entry.cFileName, L"..") != 0) {
            char *name = nd_utf8_from_wide(entry.cFileName);
            if (name != NULL) {
                size_t n = strlen(name);
                if (n > 0 && n <= 255) {
                    unsigned char header[2];
                    unsigned char zero = 0;
                    header[0] = (unsigned char)n;
                    header[1] = (entry.dwFileAttributes & FILE_ATTRIBUTE_DIRECTORY) ? 4 : 8;
                    if (nd_buf_append(&packed, header, 2) != 0 ||
                        nd_buf_append(&packed, (const unsigned char *)name, n) != 0 ||
                        nd_buf_append(&packed, &zero, 1) != 0) {
                        failed = 1;
                    }
                }
                free(name);
            }
        }
        if (failed) { break; }
        if (!FindNextFileW(find, &entry)) {
            DWORD e = GetLastError();
            if (e != ERROR_NO_MORE_FILES) { failed = 1; }
            break;
        }
    }
    FindClose(find);
    if (failed) {
        free(packed.data);
        return -12;
    }
    nd_dirs[slot].data = packed.data;
    nd_dirs[slot].len = packed.len;
    nd_dirs[slot].pos = 0;
    nd_dirs[slot].used = 1;
    return (int64_t)ND_DIR_FD_BASE + slot;
}

int64_t zc_host_getdents(int64_t fd, int64_t buf, int64_t cap) {
    int slot = nd_dir_index(fd);
    if (slot < 0 || !nd_dirs[slot].used) { return -9; }
    if (buf == 0 || cap < 0) { return -22; }
    nd_dir *d = &nd_dirs[slot];
    size_t left = d->len - d->pos;
    if (left == 0) { return 0; }
    size_t take = left;
    if (take > (size_t)cap) {
        take = 0;
        size_t p = d->pos;
        while (p < d->len) {
            if (p + 3 > d->len) { break; }
            size_t record = 3 + d->data[p];
            if (p + record > d->len) { break; }
            if (take + record > (size_t)cap) { break; }
            take += record;
            p += record;
        }
        if (take == 0) { return -34; }
    }
    memcpy((void *)(uintptr_t)buf, d->data + d->pos, take);
    d->pos += take;
    return (int64_t)take;
}

int64_t zc_host_lock_open(int64_t path, int64_t out) {
    (void)path; (void)out;
    return -38;
}

/* ---------------------------------------------------------------- tool calls */

typedef int64_t (*nd_tool_fn)(int64_t, int64_t, int64_t);

typedef struct {
    nd_tool_fn fn;
    int64_t h;
    int64_t sp;
    int rc;
} nd_worker;

static DWORD WINAPI nd_worker_main(LPVOID arg) {
    nd_worker *w = (nd_worker *)arg;
    if (setjmp(g_exit_jmp) != 0) {
        w->rc = (int)g_exit_code;
        g_exit_armed = 0;
        return 0;
    }
    g_exit_armed = 1;
    int64_t rc = w->fn(w->h, w->sp, 0);
    g_exit_armed = 0;
    w->rc = (int)(rc & 255);
    return 0;
}

static int nd_call_tool(nd_tool_fn fn, int64_t h, int64_t sp) {
    static const SIZE_T reserves[] = {
        (SIZE_T)ND_STACK_RESERVE_BYTES,
        (SIZE_T)(512ULL * 1024ULL * 1024ULL),
        (SIZE_T)(256ULL * 1024ULL * 1024ULL),
        (SIZE_T)(128ULL * 1024ULL * 1024ULL),
    };
    nd_worker w;
    w.fn = fn;
    w.h = h;
    w.sp = sp;
    w.rc = 120;
    HANDLE thread = NULL;
    DWORD last = 0;
    for (size_t i = 0; i < sizeof(reserves) / sizeof(reserves[0]); ++i) {
        thread = CreateThread(NULL, reserves[i], nd_worker_main, &w,
                              STACK_SIZE_PARAM_IS_A_RESERVATION, NULL);
        if (thread != NULL) { break; }
        last = GetLastError();
    }
    if (thread == NULL) {
        return nd_fail("cannot allocate compiler stack (Win32 error %lu)", (unsigned long)last);
    }
    DWORD wait = WaitForSingleObject(thread, INFINITE);
    CloseHandle(thread);
    if (wait != WAIT_OBJECT_0) {
        return nd_fail("cannot wait for compiler worker (Win32 error %lu)",
                       (unsigned long)GetLastError());
    }
    return w.rc;
}

static int nd_run_tool(nd_tool_fn fn, int argc, char **argv,
                       const unsigned char *input, size_t input_len, nd_buf *out) {
    uint64_t *sp = (uint64_t *)calloc((size_t)argc + 4U, sizeof(uint64_t));
    if (sp == NULL) { return nd_fail("out of memory"); }
    sp[0] = (uint64_t)argc;
    for (int i = 0; i < argc; ++i) {
        sp[1 + i] = (uint64_t)(uintptr_t)argv[i];
    }
    sp[argc + 1] = 0;
    sp[argc + 2] = 0;
    void *h = calloc(1, 65536U);
    if (h == NULL) {
        free(sp);
        return nd_fail("out of memory");
    }
    g_capture.len = 0;
    g_capture_output = 1;
    g_stdin_data = input;
    g_stdin_len = input_len;
    g_stdin_pos = 0;
    g_capture_stdin = input != NULL;
    int rc = nd_call_tool(fn, (int64_t)(uintptr_t)h, (int64_t)(uintptr_t)sp);
    g_capture_output = 0;
    g_capture_stdin = 0;
    g_stdin_data = NULL;
    free(h);
    free(sp);
    out->data = g_capture.data;
    out->len = g_capture.len;
    out->cap = g_capture.cap;
    g_capture.data = NULL;
    g_capture.len = 0;
    g_capture.cap = 0;
    return rc;
}

static int nd_run_fmt(int argc, char **argv) {
    uint64_t *sp = (uint64_t *)calloc((size_t)argc + 4U, sizeof(uint64_t));
    if (sp == NULL) { return nd_fail("out of memory"); }
    sp[0] = (uint64_t)argc;
    for (int i = 0; i < argc; ++i) {
        sp[1 + i] = (uint64_t)(uintptr_t)argv[i];
    }
    sp[argc + 1] = 0;
    sp[argc + 2] = 0;
    void *h = calloc(1, 65536U);
    if (h == NULL) { free(sp); return nd_fail("out of memory"); }
    int rc = nd_call_tool(zc_fmt_main, (int64_t)(uintptr_t)h, (int64_t)(uintptr_t)sp);
    free(h);
    free(sp);
    return rc;
}

/* ---------------------------------------------------------------- paths/options */

static char *nd_default_output(const char *src, int windows_ext) {
    size_t n = strlen(src);
    if (windows_ext && n >= 4 && strcmp(src + n - 4, ".zcr") == 0) { n -= 4; }
    char *out;
    if (windows_ext) {
        out = (char *)malloc(n + 5);
        if (out == NULL) { return NULL; }
        memcpy(out, src, n);
        memcpy(out + n, ".exe", 5);
    } else {
        out = (char *)malloc(n + 1);
        if (out == NULL) { return NULL; }
        memcpy(out, src, n);
        out[n] = '\0';
    }
    return out;
}

static int nd_same_path(const char *a, const char *b) {
    if (a == NULL || b == NULL) { return 0; }
    wchar_t *wa = nd_wide_from_utf8(a);
    wchar_t *wb = nd_wide_from_utf8(b);
    if (wa == NULL || wb == NULL) { free(wa); free(wb); return 0; }
    DWORD ca = GetFullPathNameW(wa, 0, NULL, NULL);
    DWORD cb = GetFullPathNameW(wb, 0, NULL, NULL);
    int same = 0;
    if (ca != 0 && cb != 0) {
        wchar_t *fa = (wchar_t *)malloc((size_t)ca * sizeof(wchar_t));
        wchar_t *fb = (wchar_t *)malloc((size_t)cb * sizeof(wchar_t));
        if (fa != NULL && fb != NULL &&
            GetFullPathNameW(wa, ca, fa, NULL) != 0 &&
            GetFullPathNameW(wb, cb, fb, NULL) != 0) {
            same = _wcsicmp(fa, fb) == 0;
        }
        free(fa);
        free(fb);
    }
    free(wa);
    free(wb);
    return same;
}

typedef struct {
    int cmd;                    /* 0 build, 1 check */
    const char *src;
    const char *out;
    int safety;                 /* 0 default, 1 --safe, 2 --raw */
    int opt;
    int guard;
    const char *stack;
    const char *stdlib;
    char **mods;
    int nmods;
} nd_build_opts;

static void nd_free_build_opts(nd_build_opts *o) {
    if (o->mods != NULL) {
        for (int i = 0; i < o->nmods; ++i) { free(o->mods[i]); }
        free(o->mods);
    }
}

static int nd_build_command(int argc, char **argv) {
    nd_build_opts o;
    memset(&o, 0, sizeof(o));
    o.cmd = strcmp(argv[1], "check") == 0 ? 1 : 0;
    o.out = NULL;
    o.mods = (char **)calloc(512U + 1U, sizeof(char *));
    if (o.mods == NULL) { return nd_fail("out of memory"); }
    int ai = 2;
    int saw_stack = 0;
    int seen_src = 0;
    int rc = 0;
    while (ai < argc) {
        char *a = argv[ai];
        if (strcmp(a, "-h") == 0 || strcmp(a, "--help") == 0) {
            nd_free_build_opts(&o);
            return nd_usage(1);
        }
        if (strcmp(a, "-o") == 0) {
            if (ai + 1 >= argc) { nd_free_build_opts(&o); return nd_usage(0); }
            o.out = argv[++ai];
        } else if (strcmp(a, "--opt") == 0) {
            o.opt = 1;
        } else if (strcmp(a, "--safe") == 0) {
            if (o.safety == 2) {
                nd_free_build_opts(&o);
                return nd_bad("--safe and --raw are mutually exclusive");
            }
            o.safety = 1;
        } else if (strcmp(a, "--raw") == 0) {
            if (o.safety == 1) {
                nd_free_build_opts(&o);
                return nd_bad("--safe and --raw are mutually exclusive");
            }
            o.safety = 2;
        } else if (strcmp(a, ND_TARGET_STR) == 0) {
            /* default and only supported host target */
        } else if (strncmp(a, "--target=", 9) == 0) {
            nd_free_build_opts(&o);
            return nd_bad("standalone driver target is " ND_HOST_TARGET ": %s", a + 9);
        } else if (strcmp(a, "--module-source") == 0) {
            if (ai + 1 >= argc || argv[ai + 1][0] == '\0') {
                nd_free_build_opts(&o);
                return nd_usage(0);
            }
            const char *v = argv[++ai];
            if (o.nmods >= 512) {
                nd_free_build_opts(&o);
                return nd_bad("too many --module-source options");
            }
            o.mods[o.nmods] = nd_cat3("--module-source=", v, NULL);
            if (o.mods[o.nmods] == NULL) { nd_free_build_opts(&o); return nd_fail("out of memory"); }
            o.nmods++;
        } else if (strncmp(a, "--module-source=", 16) == 0) {
            if (a[16] == '\0') {
                nd_free_build_opts(&o);
                return nd_usage(0);
            }
            if (o.nmods >= 512) {
                nd_free_build_opts(&o);
                return nd_bad("too many --module-source options");
            }
            o.mods[o.nmods] = nd_cat3(a, "", NULL);
            if (o.mods[o.nmods] == NULL) { nd_free_build_opts(&o); return nd_fail("out of memory"); }
            o.nmods++;
        } else if (strncmp(a, "--stdlib-root=", 14) == 0) {
            if (a[14] == '\0') {
                nd_free_build_opts(&o);
                return nd_usage(0);
            }
            o.stdlib = a;
        } else if (strcmp(a, "--stdlib-root") == 0) {
            if (ai + 1 >= argc || argv[ai + 1][0] == '\0') {
                nd_free_build_opts(&o);
                return nd_usage(0);
            }
            char *flag = nd_cat3("--stdlib-root=", argv[++ai], NULL);
            if (flag == NULL) { nd_free_build_opts(&o); return nd_fail("out of memory"); }
            o.stdlib = flag;
        } else if (strncmp(a, "--stack=", 8) == 0) {
            if (saw_stack != 0) {
                nd_free_build_opts(&o);
                return nd_bad("--stack may be specified only once");
            }
            if (a[8] == '\0') { nd_free_build_opts(&o); return nd_usage(0); }
            o.stack = a;
            saw_stack = 1;
        } else if (strcmp(a, "--stack-guard") == 0) {
            o.guard = 1;
        } else if (strcmp(a, "--backend=native") == 0) {
            /* accepted for CLI parity */
        } else if (strcmp(a, "--backend=llvm") == 0) {
            nd_free_build_opts(&o);
            return nd_bad("--backend=llvm requires external Clang and is outside the single-file native proof");
        } else if (strncmp(a, "--backend=", 10) == 0) {
            nd_free_build_opts(&o);
            return nd_bad("unknown --backend (expected native): %s", a + 10);
        } else if (strncmp(a, "--", 2) == 0) {
            nd_free_build_opts(&o);
            return nd_usage(0);
        } else if (!seen_src) {
            o.src = a;
            seen_src = 1;
        } else {
            nd_free_build_opts(&o);
            return nd_usage(0);
        }
        ++ai;
    }
    if (o.src == NULL) { nd_free_build_opts(&o); return nd_usage(0); }

    char *owned_out = NULL;
    if (o.out == NULL) {
        owned_out = nd_default_output(o.src, 1);
        if (owned_out == NULL) { nd_free_build_opts(&o); return nd_fail("out of memory"); }
        o.out = owned_out;
    }
    if (o.cmd == 0 && strcmp(o.out, "-") != 0) {
        if (nd_same_path(o.src, o.out) != 0) {
            rc = nd_bad("-o points at the source file itself: %s", o.out);
            free(owned_out);
            nd_free_build_opts(&o);
            return rc;
        }
        for (int i = 0; i < o.nmods; ++i) {
            if (nd_same_path(o.mods[i] + 16, o.out) != 0) {
                rc = nd_bad("-o points at a listed module source: %s", o.out);
                free(owned_out);
                nd_free_build_opts(&o);
                return rc;
            }
        }
    }

    char *cwd = nd_getcwd_utf8();
    if (cwd == NULL) {
        free(owned_out);
        nd_free_build_opts(&o);
        return nd_fail("cannot determine current directory");
    }
    char *cwd_flag = nd_cat3("--source-cwd=", cwd, NULL);
    if (cwd_flag == NULL) {
        free(cwd); free(owned_out); nd_free_build_opts(&o);
        return nd_fail("out of memory");
    }

    char *cc[576];
    int cn = 0;
    cc[cn++] = argv[0];
    cc[cn++] = (char *)o.src;
    cc[cn++] = (char *)ND_TARGET_STR;
    cc[cn++] = (char *)(o.cmd == 1 ? "--emit=ir" : ND_EMIT_STR);
    cc[cn++] = cwd_flag;
    cc[cn++] = (char *)(o.stdlib != NULL ? o.stdlib : "--embedded-std");
    if (o.safety != 2) { cc[cn++] = (char *)"--safe"; }
    if (o.opt != 0) { cc[cn++] = (char *)"--opt"; }
    if (o.stack != NULL) { cc[cn++] = (char *)o.stack; }
    if (o.guard != 0) { cc[cn++] = (char *)"--stack-guard"; }
    for (int i = 0; i < o.nmods; ++i) { cc[cn++] = o.mods[i]; }
    cc[cn] = NULL;

    nd_buf asm_buf = {NULL, 0, 0};
    int ccode = nd_run_tool(zc_compiler_main, cn, cc, NULL, 0, &asm_buf);
    if (ccode != 0) {
        free(asm_buf.data);
        free(cwd_flag);
        free(cwd);
        if (o.cmd == 1) {
            free(owned_out);
            nd_free_build_opts(&o);
            return ccode;
        }
        nd_eprintf("zincar: compile failed: %s\n", o.src);
        free(owned_out);
        nd_free_build_opts(&o);
        return 1;
    }
    if (o.cmd == 1) {
        free(asm_buf.data);
        free(cwd_flag);
        free(cwd);
        free(owned_out);
        nd_free_build_opts(&o);
        return 0;
    }

    char *as_argv[4];
    as_argv[0] = (char *)"zincar-as";
    as_argv[1] = (char *)"--stdin";
    as_argv[2] = (char *)ND_TARGET_STR;
    as_argv[3] = NULL;
    nd_buf img_buf = {NULL, 0, 0};
    int acode = nd_run_tool(zc_assembler_main, 3, as_argv,
                            asm_buf.data, asm_buf.len, &img_buf);
    free(asm_buf.data);
    if (acode != 0 || img_buf.len == 0) {
        free(img_buf.data);
        free(cwd_flag);
        free(cwd);
        free(owned_out);
        nd_free_build_opts(&o);
        return nd_fail("assemble failed: %s", o.src);
    }

    if (strcmp(o.out, "-") == 0) {
        int64_t w = nd_write_handle(GetStdHandle(STD_OUTPUT_HANDLE), img_buf.data, img_buf.len);
        if (w < 0) {
            rc = nd_fail("cannot write output to stdout");
        } else {
            rc = 0;
        }
    } else {
        wchar_t *wo = nd_wide_from_utf8(o.out);
        HANDLE out = (wo == NULL) ? INVALID_HANDLE_VALUE :
            CreateFileW(wo, GENERIC_WRITE, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                        NULL, CREATE_ALWAYS, FILE_ATTRIBUTE_NORMAL, NULL);
        DWORD create_err = GetLastError();
        free(wo);
        if (out == INVALID_HANDLE_VALUE) {
            rc = nd_fail("cannot create output: %s (Win32 error %lu)",
                         o.out, (unsigned long)create_err);
        } else {
            int64_t w = nd_write_handle(out, img_buf.data, img_buf.len);
            BOOL closed = CloseHandle(out);
            if (w < 0 || !closed) {
                rc = nd_fail("cannot write output: %s", o.out);
            } else {
                rc = 0;
            }
        }
    }
    free(img_buf.data);
    free(cwd_flag);
    free(cwd);
    free(owned_out);
    nd_free_build_opts(&o);
    return rc;
}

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

/* ---------------------------------------------------------------- in-memory PE execution */

typedef struct { uint32_t rva, size, raw, rawsize, pages; } nd_region;
static wchar_t *nd_script_command;
static uintptr_t nd_text_start, nd_text_end;

static int nd_win_in_region(const nd_region *r, uint64_t p, uint64_t n) {
    return p >= r->rva && p <= (uint64_t)r->rva + r->size && n <= (uint64_t)r->rva + r->size - p;
}

static const char *nd_cstring(const uint8_t *m, const nd_region *r, uint64_t p) {
    if (!nd_win_in_region(r, p, 1)) { return NULL; }
    size_t left = (size_t)((uint64_t)r->rva + r->size - p);
    if (left > 128) { left = 128; }
    return memchr(m + p, 0, left) ? (const char *)(m + p) : NULL;
}

static uint32_t nd_u32(const void *p) { uint32_t v; memcpy(&v, p, 4); return v; }
static uint64_t nd_u64(const void *p) { uint64_t v; memcpy(&v, p, 8); return v; }
static uint16_t nd_u16(const void *p) { uint16_t v; memcpy(&v, p, 2); return v; }

static wchar_t *WINAPI nd_get_command(void) { return nd_script_command; }

static uintptr_t nd_script_import(const char *dll, const char *name) {
    static const char *const kernel[] = {
        "GetStdHandle", "WriteFile", "ReadFile", "CloseHandle", "GetLastError",
        "ExitProcess", "GetCurrentProcessId", "MultiByteToWideChar", "CreateFileW",
        "GetFileAttributesExW", "MoveFileExW", "DeleteFileW", "CreateDirectoryW",
        "SetCurrentDirectoryW", "LockFileEx", "Sleep", "QueryPerformanceCounter",
        "QueryPerformanceFrequency", "GetFileInformationByHandleEx", "VirtualFree",
        "WideCharToMultiByte", "VirtualAlloc", "GetCommandLineW", "VirtualQuery",
        "GetEnvironmentStringsW", "FreeEnvironmentStringsW", "LocalFree",
        "GetSystemTimePreciseAsFileTime",
    };
    if (strcmp(dll, "SHELL32.dll") == 0 && strcmp(name, "CommandLineToArgvW") == 0) {
        HMODULE mod = LoadLibraryExW(L"shell32.dll", NULL, LOAD_LIBRARY_SEARCH_SYSTEM32);
        return mod ? (uintptr_t)GetProcAddress(mod, name) : 0;
    }
    if (strcmp(dll, "KERNEL32.dll") != 0) { return 0; }
    if (strcmp(name, "GetCommandLineW") == 0) { return (uintptr_t)nd_get_command; }
    for (size_t i = 0; i < sizeof(kernel) / sizeof(*kernel); ++i) {
        if (strcmp(name, kernel[i]) == 0) {
            return (uintptr_t)GetProcAddress(GetModuleHandleW(L"kernel32.dll"), name);
        }
    }
    return 0;
}

static int nd_directory(const IMAGE_DATA_DIRECTORY *d, const nd_region *s) {
    return d->Size && nd_win_in_region(s, d->VirtualAddress, d->Size);
}

static int nd_patch_imports(uint8_t *m, const IMAGE_OPTIONAL_HEADER64 *o, const nd_region *data) {
    const IMAGE_DATA_DIRECTORY *d = &o->DataDirectory[IMAGE_DIRECTORY_ENTRY_IMPORT];
    const IMAGE_DATA_DIRECTORY *iat = &o->DataDirectory[IMAGE_DIRECTORY_ENTRY_IAT];
    if (!nd_directory(d, data) || !nd_directory(iat, data) || d->Size < 40 ||
        d->Size > 60 || (d->Size % 20)) { return 0; }
    for (uint32_t off = 0; off < d->Size; off += 20) {
        const uint8_t *p = m + d->VirtualAddress + off;
        uint32_t lookup = nd_u32(p), dll = nd_u32(p + 12), slot = nd_u32(p + 16);
        if (!lookup && !slot && !dll && !nd_u32(p + 4) && !nd_u32(p + 8)) {
            return off == d->Size - 20;
        }
        if (off == d->Size - 20 || nd_u32(p + 4) || nd_u32(p + 8) ||
            !nd_win_in_region(data, lookup, 8) || lookup == slot) { return 0; }
        const char *module = nd_cstring(m, data, dll);
        if (!module) { return 0; }
        for (uint64_t i = 0; ; i += 8) {
            uint64_t l = lookup + i, a = slot + i;
            if (!nd_win_in_region(data, l, 8) ||
                !(a >= iat->VirtualAddress && a <= (uint64_t)iat->VirtualAddress + iat->Size &&
                  8 <= (uint64_t)iat->VirtualAddress + iat->Size - a)) {
                return 0;
            }
            uint64_t symbol = nd_u64(m + l);
            if (symbol != nd_u64(m + a)) { return 0; }
            if (!symbol) { break; }
            if (!nd_win_in_region(data, symbol, 3)) { return 0; }
            const char *name = nd_cstring(m, data, symbol + 2);
            if (!name) { return 0; }
            uint64_t target = nd_script_import(module, name);
            if (!target) { return 0; }
            memcpy(m + a, &target, 8);
        }
    }
    return 0;
}

static int nd_patch_relocs(uint8_t *m, const IMAGE_OPTIONAL_HEADER64 *o,
                           const nd_region *text, const nd_region *reloc,
                           const nd_region *data) {
    const IMAGE_DATA_DIRECTORY *d = &o->DataDirectory[IMAGE_DIRECTORY_ENTRY_BASERELOC];
    if (!reloc->size) { return !d->Size && !d->VirtualAddress; }
    if (d->VirtualAddress != reloc->rva || d->Size != reloc->size) { return 0; }
    const uint8_t *p = m + reloc->rva;
    uint32_t off = 0;
    uint64_t previous_end = 0;
    while (off < d->Size) {
        if (d->Size - off < 8) { return 0; }
        uint32_t page = nd_u32(p + off), size = nd_u32(p + off + 4);
        if ((page % ND_PAGE_BYTES) || size < 8 || (size % 4) || size > d->Size - off) { return 0; }
        for (uint32_t i = 8; i < size; i += 2) {
            uint16_t entry = nd_u16(p + off + i);
            if (!entry) { continue; }
            uint64_t site = (uint64_t)page + (entry & 4095);
            if ((entry >> 12) != IMAGE_REL_BASED_DIR64 || site < previous_end ||
                !nd_win_in_region(text, site, 8)) { return 0; }
            previous_end = site + 8;
            uint64_t old = nd_u64(m + site);
            if (old < o->ImageBase) { return 0; }
            uint64_t target = old - o->ImageBase;
            if (!nd_win_in_region(text, target, 1) && !nd_win_in_region(data, target, 1)) { return 0; }
            uint64_t ptr = (uint64_t)(uintptr_t)(m + target);
            memcpy(m + site, &ptr, 8);
        }
        off += size;
    }
    return 1;
}

static DWORD WINAPI nd_call_entry(void *entry) {
    void (*start)(void) = (void (*)(void))entry;
    start();
    return 0;
}

static BOOL WINAPI nd_interrupted(DWORD event) {
    if (event != CTRL_C_EVENT && event != CTRL_BREAK_EVENT) { return FALSE; }
    ExitProcess(130);
}

static void nd_signal_exit(unsigned signal) {
    static const char prefix[] = "zincar: JIT script terminated by signal ";
    char msg[sizeof(prefix) + 16];
    size_t n = sizeof(prefix) - 1;
    memcpy(msg, prefix, n);
    unsigned v = signal;
    char digits[8];
    int d = 0;
    do { digits[d++] = (char)('0' + (v % 10)); v /= 10; } while (v != 0);
    while (d > 0) { msg[n++] = digits[--d]; }
    msg[n++] = '\n';
    HANDLE h = GetStdHandle(STD_ERROR_HANDLE);
    if (h != NULL && h != INVALID_HANDLE_VALUE) {
        DWORD wrote = 0;
        WriteFile(h, msg, (DWORD)n, &wrote, NULL);
    }
    ExitProcess(128U + signal);
}

static LONG WINAPI nd_script_fault(EXCEPTION_POINTERS *ep) {
    uintptr_t pc = (uintptr_t)ep->ExceptionRecord->ExceptionAddress;
    if (pc < nd_text_start || pc >= nd_text_end) { return EXCEPTION_CONTINUE_SEARCH; }
    DWORD code = ep->ExceptionRecord->ExceptionCode;
    if (code == EXCEPTION_ACCESS_VIOLATION || code == EXCEPTION_STACK_OVERFLOW) {
        nd_signal_exit(11);
    }
    if (code == EXCEPTION_ILLEGAL_INSTRUCTION) { nd_signal_exit(4); }
    if (code == EXCEPTION_INT_DIVIDE_BY_ZERO || code == EXCEPTION_FLT_DIVIDE_BY_ZERO) {
        nd_signal_exit(8);
    }
    return EXCEPTION_CONTINUE_SEARCH;
}

static DWORD nd_wait_status(HANDLE h) {
    DWORD code = 1;
    if (h && WaitForSingleObject(h, INFINITE) == WAIT_OBJECT_0) {
        GetExitCodeProcess(h, &code);
    }
    if (h) { CloseHandle(h); }
    return code;
}

static int nd_execute_image(const unsigned char *file, size_t size) {
    IMAGE_NT_HEADERS64 h;
    IMAGE_SECTION_HEADER sec[3];
    nd_region regs[3] = {{0}};
    static const char names[3][8] = {".text", ".rdata", ".reloc"};
    static const uint32_t flags[] = {0x60000020, 0xc0000040, 0x42000040};
    if (size < 512 || nd_u16(file) != IMAGE_DOS_SIGNATURE || nd_u32(file + 60) != 64) {
        return nd_fail("unexpected Zincar PE image layout, import or relocation");
    }
    memcpy(&h, file + 64, sizeof h);
    uint16_t count = h.FileHeader.NumberOfSections;
    const IMAGE_OPTIONAL_HEADER64 *o = &h.OptionalHeader;
    if (h.Signature != IMAGE_NT_SIGNATURE || h.FileHeader.Machine != IMAGE_FILE_MACHINE_AMD64 ||
        h.FileHeader.SizeOfOptionalHeader != sizeof *o || h.FileHeader.Characteristics != 34 ||
        (count != 2 && count != 3) || o->Magic != IMAGE_NT_OPTIONAL_HDR64_MAGIC ||
        o->NumberOfRvaAndSizes != IMAGE_NUMBEROF_DIRECTORY_ENTRIES ||
        o->Subsystem != IMAGE_SUBSYSTEM_WINDOWS_CUI ||
        o->SizeOfHeaders != 512 || o->SizeOfImage > ND_IMAGE_CAP ||
        o->SectionAlignment != ND_PAGE_BYTES || o->FileAlignment != 512 ||
        o->SizeOfStackReserve < 1024U * 1024U ||
        o->SizeOfStackReserve > 1024U * 1024U * 1024U ||
        (o->SizeOfStackReserve % ND_PAGE_BYTES)) {
        return nd_fail("unexpected Zincar PE image layout, import or relocation");
    }
    uint32_t rva = ND_PAGE_BYTES, raw = 512;
    memcpy(sec, file + 64 + sizeof h, count * sizeof *sec);
    for (uint16_t i = 0; i < count; ++i) {
        const IMAGE_SECTION_HEADER *s = &sec[i];
        uint32_t bytes = s->Misc.VirtualSize;
        if (memcmp(s->Name, names[i], 8) ||
            s->Characteristics != flags[i] || s->PointerToRawData != raw ||
            s->VirtualAddress != rva || bytes == 0 || bytes > ND_IMAGE_CAP ||
            s->SizeOfRawData != (bytes + 511) / 512 * 512 ||
            !(raw >= 512 && raw <= size && s->SizeOfRawData <= size - raw)) {
            return nd_fail("unexpected Zincar PE image layout, import or relocation");
        }
        uint32_t pages = (bytes + ND_PAGE_BYTES - 1) / ND_PAGE_BYTES * ND_PAGE_BYTES;
        regs[i] = (nd_region){rva, bytes, raw, s->SizeOfRawData, pages};
        rva += pages;
        raw += s->SizeOfRawData;
    }
    if (raw != size || rva != o->SizeOfImage ||
        !nd_win_in_region(&regs[0], o->AddressOfEntryPoint, 1)) {
        return nd_fail("unexpected Zincar PE image layout, import or relocation");
    }
    for (size_t i = 0; i < IMAGE_NUMBEROF_DIRECTORY_ENTRIES; ++i) {
        if (i != IMAGE_DIRECTORY_ENTRY_IMPORT && i != IMAGE_DIRECTORY_ENTRY_IAT &&
            i != IMAGE_DIRECTORY_ENTRY_BASERELOC &&
            (o->DataDirectory[i].Size || o->DataDirectory[i].VirtualAddress)) {
            return nd_fail("unexpected Zincar PE image layout, import or relocation");
        }
    }
    SYSTEM_INFO sys;
    GetSystemInfo(&sys);
    if (sys.dwPageSize != ND_PAGE_BYTES) {
        return nd_fail("unsupported host page size");
    }
    uint8_t *m = VirtualAlloc(NULL, rva, MEM_RESERVE | MEM_COMMIT, PAGE_READWRITE);
    if (!m) { return nd_fail("cannot allocate JIT image"); }
    memcpy(m, file, 512);
    for (uint16_t i = 0; i < count; ++i) {
        memcpy(m + regs[i].rva, file + regs[i].raw, regs[i].size);
    }
    if (!nd_patch_relocs(m, o, &regs[0], &regs[2], &regs[1]) ||
        !nd_patch_imports(m, o, &regs[1])) {
        VirtualFree(m, 0, MEM_RELEASE);
        return nd_fail("unexpected Zincar PE image layout, import or relocation");
    }
    DWORD old;
    if (!VirtualProtect(m, ND_PAGE_BYTES, PAGE_READONLY, &old) ||
        !VirtualProtect(m + regs[0].rva, regs[0].pages, PAGE_EXECUTE_READ, &old) ||
        (count == 3 && !VirtualProtect(m + regs[2].rva, regs[2].pages, PAGE_READONLY, &old)) ||
        !FlushInstructionCache(GetCurrentProcess(), m + regs[0].rva, regs[0].size)) {
        VirtualFree(m, 0, MEM_RELEASE);
        return nd_fail("cannot finalize JIT page permissions");
    }
    SetErrorMode(SEM_FAILCRITICALERRORS | SEM_NOGPFAULTERRORBOX);
    nd_text_start = (uintptr_t)(m + regs[0].rva);
    nd_text_end = nd_text_start + regs[0].size;
    void *handler = AddVectoredExceptionHandler(1, nd_script_fault);
    if (!handler) {
        VirtualFree(m, 0, MEM_RELEASE);
        return nd_fail("cannot install JIT fault handler");
    }
    SetConsoleCtrlHandler(nd_interrupted, TRUE);
    HANDLE thread = CreateThread(NULL, (SIZE_T)o->SizeOfStackReserve, nd_call_entry,
                                 m + o->AddressOfEntryPoint, STACK_SIZE_PARAM_IS_A_RESERVATION, NULL);
    DWORD code = thread ? nd_wait_status(thread) : (DWORD)nd_fail("cannot create script stack");
    SetConsoleCtrlHandler(nd_interrupted, FALSE);
    RemoveVectoredExceptionHandler(handler);
    VirtualFree(m, 0, MEM_RELEASE);
    return (int)code;
}

static wchar_t *nd_quote(wchar_t *const *argv) {
    wchar_t *line = (wchar_t *)calloc(ND_CMD_CAP, sizeof *line);
    size_t i = 0;
    if (!line) { return NULL; }
#define PUSH(c) do { if (i == ND_CMD_CAP - 1) goto long_command; line[i++] = (c); } while (0)
    for (size_t a = 0; argv[a]; ++a) {
        const wchar_t *p = argv[a];
        if (a) PUSH(L' ');
        PUSH(L'"');
        size_t slashes = 0;
        for (;; ++p) {
            if (*p == L'\\') { ++slashes; continue; }
            size_t n = slashes * ((*p == L'"' || !*p) ? 2 : 1);
            if (*p == L'"') { ++n; }
            while (n--) { PUSH(L'\\'); }
            slashes = 0;
            if (!*p) { break; }
            PUSH(*p);
        }
        PUSH(L'"');
    }
#undef PUSH
    return line;
long_command:
    free(line);
    return NULL;
}

/* ---------------------------------------------------------------- run command */

static int nd_run_command(int argc, char **argv, wchar_t **wargv) {
    const char *src = NULL;
    const wchar_t *wsrc = NULL;
    int src_index = -1;
    int safety = 0;
    int saw_stack = 0;
    const char *stack_flag = NULL;
    const char *stdlib_flag = NULL;
    char **prog = (char **)calloc((size_t)argc + 1U, sizeof(char *));
    int *prog_widx = (int *)calloc((size_t)argc + 1U, sizeof(int));
    if (prog == NULL || prog_widx == NULL) { return nd_fail("out of memory"); }
    int nprog = 0;
    int ai = 2;
    char *owned_stdlib = NULL;
    while (ai < argc) {
        char *a = argv[ai];
        if (strcmp(a, "--") == 0) {
            for (++ai; ai < argc; ++ai) {
                prog_widx[nprog] = ai;
                prog[nprog++] = argv[ai];
            }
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
            owned_stdlib = nd_cat3("--stdlib-root=", v, NULL);
            if (owned_stdlib == NULL) { return nd_fail("out of memory"); }
            stdlib_flag = owned_stdlib;
        } else if (strcmp(a, "-o") == 0 || strncmp(a, "--llvm-O=", 9) == 0 ||
                   strncmp(a, "--bootstrap=", 12) == 0) {
            return nd_bad("-o, --llvm-O and --bootstrap select build behavior and are not supported by "
                          "single-file JIT run; use zincar build");
        } else if (a[0] == '-') {
            return nd_usage(0);
        } else if (src == NULL) {
            src = a;
            wsrc = wargv[ai];
            src_index = ai;
        } else {
            prog_widx[nprog] = ai;
            prog[nprog++] = a;
            for (++ai; ai < argc; ++ai) {
                prog_widx[nprog] = ai;
                prog[nprog++] = argv[ai];
            }
            break;
        }
        ++ai;
    }
    if (src == NULL) {
        return nd_bad("bare 'zincar run' is reserved for future project mode and is not implemented; "
                      "run a single file: zincar run ./script.zcr -- args, or use 'zincar build' then "
                      "execute the artifact");
    }

    char *cwd = nd_getcwd_utf8();
    if (cwd == NULL) { return nd_fail("cannot determine current directory"); }
    char *cwd_flag = nd_cat3("--source-cwd=", cwd, NULL);
    if (cwd_flag == NULL) { return nd_fail("out of memory"); }

    char *cc_argv[16];
    int cn = 0;
    cc_argv[cn++] = argv[0];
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
    int rc = nd_run_tool(zc_compiler_main, cn, cc_argv, NULL, 0, &asm_buf);
    if (rc != 0) {
        free(asm_buf.data);
        free(cwd_flag);
        free(cwd);
        return rc;
    }
    char *as_argv[4];
    as_argv[0] = (char *)"zincar-as";
    as_argv[1] = (char *)"--stdin";
    as_argv[2] = (char *)ND_TARGET_STR;
    as_argv[3] = NULL;
    nd_buf img_buf = {NULL, 0, 0};
    rc = nd_run_tool(zc_assembler_main, 3, as_argv, asm_buf.data, asm_buf.len, &img_buf);
    free(asm_buf.data);
    if (rc != 0 || img_buf.len == 0) {
        free(img_buf.data);
        free(cwd_flag);
        free(cwd);
        return rc != 0 ? rc : nd_fail("assemble failed: %s", src);
    }

    wchar_t **script_argv = (wchar_t **)calloc((size_t)nprog + 2U, sizeof(wchar_t *));
    if (script_argv == NULL) { return nd_fail("out of memory"); }
    (void)src_index;
    script_argv[0] = (wchar_t *)wsrc;
    for (int i = 0; i < nprog; ++i) {
        script_argv[1 + i] = wargv[prog_widx[i]];
    }
    script_argv[1 + nprog] = NULL;
    nd_script_command = nd_quote(script_argv);
    if (nd_script_command == NULL) {
        return nd_fail("script arguments are too long");
    }
    rc = nd_execute_image(img_buf.data, img_buf.len);
    free(nd_script_command);
    nd_script_command = NULL;
    free(script_argv);
    free(img_buf.data);
    free(prog);
    free(prog_widx);
    free(cwd_flag);
    free(cwd);
    free(owned_stdlib);
    return rc;
}

/* ---------------------------------------------------------------- main */

int wmain(int argc, wchar_t **wargv) {
    /* Binary stdout for `build -o -`; diagnostics stay on stderr with LF. */
    _setmode(_fileno(stdout), _O_BINARY);
    _setmode(_fileno(stderr), _O_BINARY);
    char **argv = (char **)calloc((size_t)argc + 1U, sizeof(char *));
    if (argv == NULL) { return nd_fail("out of memory"); }
    for (int i = 0; i < argc; ++i) {
        argv[i] = nd_utf8_from_wide(wargv[i]);
        if (argv[i] == NULL) { return nd_fail("cannot convert command line to UTF-8"); }
    }
    argv[argc] = NULL;

    int rc = 0;
    char **base_argv = argv;
    int base_argc = argc;
    if (argc >= 2 && strcmp(argv[1], "fmt") == 0) {
        argv[1] = argv[0];
        ++argv;
        --argc;
        rc = nd_run_fmt(argc, argv);
    } else if (argc >= 2 && strcmp(argv[1], "run") == 0) {
        rc = nd_run_command(argc, argv, wargv);
    } else if (argc >= 2 && (strcmp(argv[1], "build") == 0 || strcmp(argv[1], "check") == 0)) {
        rc = nd_build_command(argc, argv);
    } else if (argc >= 2 && (strcmp(argv[1], "-h") == 0 || strcmp(argv[1], "--help") == 0)) {
        rc = nd_usage(argc == 2);
    } else {
        rc = nd_usage(0);
    }
    for (int i = 0; i < base_argc; ++i) { free(base_argv[i]); }
    free(base_argv);
    return rc;
}
