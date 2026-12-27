/* Test production hosted Win32 file operations. Windows uses real scratch
 * files and system calls; other hosts use deterministic foreign adapters
 * below to check every success, error and conversion ownership path. */
#include <stdint.h>
#include <stddef.h>
#include <string.h>

extern int64_t z_test_unlink(int64_t);
extern int64_t z_test_mkdir(int64_t, int64_t);
extern int64_t z_test_chdir(int64_t);
extern int64_t z_test_rename(int64_t, int64_t);
extern int64_t z_test_open(int64_t, int64_t);
extern int64_t z_test_create(int64_t, int64_t);
extern int64_t z_test_append(int64_t, int64_t);
extern int64_t z_test_exclusive(int64_t);
extern int64_t z_test_stat(int64_t, int64_t);
extern void *zc_host_win_current_directory_utf8(void);
extern int32_t zc_host_win_same_path(const char *, const char *);

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <stdlib.h>
#include <wchar.h>

// The fixture supplies the same conversion/ownership contract as the hosted
// CLI, but leaves the actual Win32 operations to the linked Zincar module.
void *zc_host_win_alloc_wide(uint32_t count) {
    return malloc((size_t)count * sizeof(wchar_t));
}
void *zc_host_win_path_acquire_text(const char *path) {
    if (!path) { return NULL; }
    int n = MultiByteToWideChar(CP_UTF8, 0, path, -1, NULL, 0);
    if (n <= 0) { return NULL; }
    wchar_t *wide = zc_host_win_alloc_wide((uint32_t)n);
    if (!wide) { return NULL; }
    if (MultiByteToWideChar(CP_UTF8, 0, path, -1, wide, n) <= 0) {
        free(wide);
        return NULL;
    }
    return wide;
}
void *zc_host_win_path_acquire(int64_t path) {
    return zc_host_win_path_acquire_text((const char *)(uintptr_t)path);
}
void zc_host_win_path_release(void *path) { free(path); }
int32_t zc_host_win_path_compare(const wchar_t *a, const wchar_t *b) {
    return _wcsicmp(a, b);
}
void *zc_host_win_utf8_from_wide(const wchar_t *path) {
    if (!path) { return NULL; }
    int n = WideCharToMultiByte(CP_UTF8, 0, path, -1, NULL, 0, NULL, NULL);
    if (n <= 0) { return NULL; }
    char *text = malloc((size_t)n);
    if (!text) { return NULL; }
    if (WideCharToMultiByte(CP_UTF8, 0, path, -1, text, n, NULL, NULL) <= 0) {
        free(text);
        return NULL;
    }
    return text;
}
void zc_host_win_stat_write(int64_t out, int64_t mode, int64_t size,
                            int64_t seconds, int64_t nanoseconds) {
    int64_t *record = (int64_t *)(uintptr_t)out;
    record[0] = mode; record[1] = size; record[2] = seconds; record[3] = nanoseconds;
}
static int64_t path_arg(const char *path) { return (int64_t)(uintptr_t)path; }
static int write_and_close(int64_t fd, char ch) {
    if (fd < 0) { return 0; }
    HANDLE h = (HANDLE)(uintptr_t)fd;
    DWORD written = 0;
    BOOL ok = WriteFile(h, &ch, 1, &written, NULL);
    BOOL closed = CloseHandle(h);
    return ok && written == 1 && closed;
}

int main(void) {
    char *original = zc_host_win_current_directory_utf8();
    if (!original) { return 1; }
    char dir[80];
    if (snprintf(dir, sizeof(dir), "out/host-ops-%lu", (unsigned long)GetCurrentProcessId()) < 0) {
        free(original); return 2;
    }
    if (z_test_mkdir(path_arg(dir), 0755) != 0) { free(original); return 3; }
    if (z_test_mkdir(path_arg(dir), 0755) != -17) { free(original); return 4; }
    if (z_test_chdir(path_arg(dir)) != 0) { free(original); return 5; }
    int status = 0;
    const char *source = "source-\xE2\x98\x83.txt";
    const char *target = "target.txt";
    char *current = zc_host_win_current_directory_utf8();
    if (!current || strcmp(original, current) == 0) { status = 6; }
    free(current);
    if (status) { goto done; }
    if (zc_host_win_same_path("target.txt", "TARGET.TXT") != 1 ||
        zc_host_win_same_path("target.txt", ".\\target.txt") != 1 ||
        zc_host_win_same_path("target.txt", "other.txt") != 0 ||
        zc_host_win_same_path(NULL, "target.txt") != -1) { status = 24; goto done; }

    if (!write_and_close(z_test_create(path_arg(source), 0600), 'a')) { status = 7; goto done; }
    if (!write_and_close(z_test_append(path_arg(source), 0600), 'b')) { status = 8; goto done; }
    if (!write_and_close(z_test_append(path_arg(source), 0600), 'c')) { status = 9; goto done; }
    if (!write_and_close(z_test_create(path_arg(target), 0600), 'x')) { status = 10; goto done; }
    if (z_test_rename(path_arg(source), path_arg(target)) != 0) { status = 11; goto done; }
    if (z_test_open(path_arg(source), 0) != -2) { status = 12; goto done; }
    if (z_test_open(path_arg(target), 3) != -22) { status = 13; goto done; }

    int64_t fd = z_test_open(path_arg(target), 0);
    if (fd < 0) { status = 14; goto done; }
    char data[3]; DWORD got = 0;
    HANDLE h = (HANDLE)(uintptr_t)fd;
    BOOL read_ok = ReadFile(h, data, sizeof(data), &got, NULL);
    BOOL close_ok = CloseHandle(h);
    if (!read_ok || !close_ok || got != sizeof(data) || memcmp(data, "abc", 3) != 0) {
        status = 15; goto done;
    }
    int64_t stat_record[4] = {0, 0, 0, 0};
    if (z_test_stat(path_arg(target), (int64_t)(uintptr_t)stat_record) != 0 ||
        stat_record[0] != 33188 || stat_record[1] != 3 ||
        stat_record[2] <= 0 || stat_record[3] < 0 || stat_record[3] >= 1000000000) {
        status = 16; goto done;
    }
    if (z_test_stat(path_arg(source), (int64_t)(uintptr_t)stat_record) != -2) {
        status = 17; goto done;
    }
    if (z_test_exclusive(0) != -22) { status = 18; goto done; }
    if (!write_and_close(z_test_exclusive(1), 'v')) { status = 19; goto done; }
    if (z_test_exclusive(1) != -17) { status = 20; goto done; }
    if (z_test_unlink(path_arg(target)) != 0 || z_test_unlink(path_arg(target)) != -2) {
        status = 21; goto done;
    }

done:
    (void)z_test_unlink(path_arg(source));
    (void)z_test_unlink(path_arg(target));
    (void)z_test_unlink(path_arg("valid path"));
    if (z_test_chdir(path_arg(original)) != 0 && !status) { status = 22; }
    wchar_t *wide_dir = zc_host_win_path_acquire_text(dir);
    if ((!wide_dir || !RemoveDirectoryW(wide_dir)) && !status) { status = 23; }
    free(wide_dir);
    free(original);
    return status;
}
#else
// Deterministic mock branch: intentionally invalidate last-error on release.
static int path_a, path_b;
static unsigned acquired, released, called, bad;
static unsigned live_a, live_b;
static uint32_t error_code, last_error;
static uint32_t expected_access, expected_disposition;
typedef struct {
    uint32_t attributes, creation_low, creation_high, access_low, access_high;
    uint32_t write_low, write_high, size_high, size_low;
} FileAttributeData;
_Static_assert(sizeof(FileAttributeData) == 36, "attribute record size");
_Static_assert(offsetof(FileAttributeData, write_low) == 20, "FILETIME offset");
_Static_assert(offsetof(FileAttributeData, size_high) == 28, "size offset");
static FileAttributeData attributes;
static int64_t stat_result[4];
static unsigned stat_written;
static uint32_t cwd_need, cwd_got;
static unsigned cwd_calls, cwd_converted, cwd_alloc_ok, cwd_convert_ok;
static char cwd_utf8;
static int full_a, full_b;
static unsigned compare_mode, full_calls, full_allocated, full_live_a, full_live_b, compared;
static unsigned full_fail_query, full_fail_alloc, full_fail_fill;
static int32_t compare_value;

static void reset(uint32_t error) {
    acquired = released = called = bad = live_a = live_b = 0;
    error_code = error;
    last_error = 0;
    expected_access = expected_disposition = stat_written = 0;
    memset(&attributes, 0, sizeof(attributes));
    memset(stat_result, 0, sizeof(stat_result));
    cwd_need = cwd_got = cwd_calls = cwd_converted = 0;
    cwd_alloc_ok = cwd_convert_ok = 1;
    compare_mode = full_calls = full_allocated = full_live_a = full_live_b = compared = 0;
    full_fail_query = full_fail_alloc = full_fail_fill = 0;
    compare_value = 0;
}

void *zc_host_win_path_acquire(int64_t path) {
    ++acquired;
    if (path == 1 && !live_a) { live_a = 1; return &path_a; }
    if (path == 2 && !live_b) { live_b = 1; return &path_b; }
    return 0;
}

void *zc_host_win_path_acquire_text(const char *path) {
    if (compare_mode) {
        if (path && strcmp(path, "path a") == 0) { return zc_host_win_path_acquire(1); }
        if (path && strcmp(path, "path b") == 0) { return zc_host_win_path_acquire(2); }
        return zc_host_win_path_acquire(3);
    }
    return zc_host_win_path_acquire(path && strcmp(path, "valid path") == 0 ? 1 : 3);
}

void zc_host_win_path_release(void *path) {
    if (path == &path_a && live_a) { live_a = 0; ++released; }
    else if (path == &path_b && live_b) { live_b = 0; ++released; }
    else if (path == &full_a && full_live_a) { full_live_a = 0; ++released; }
    else if (path == &full_b && full_live_b) { full_live_b = 0; ++released; }
    else if (path) { ++bad; }
    last_error = 87;
}

static int32_t result(unsigned operation) {
    if (called) { ++bad; }
    called = operation;
    last_error = error_code;
    return error_code ? 0 : 1;
}

int32_t DeleteFileW(void *path) {
    if (path != &path_a || !live_a) { ++bad; }
    return result(1);
}

int32_t CreateDirectoryW(void *path, int64_t security) {
    if (path != &path_a || !live_a || security != 0) { ++bad; }
    return result(2);
}

int32_t SetCurrentDirectoryW(void *path) {
    if (path != &path_a || !live_a) { ++bad; }
    return result(3);
}

int32_t MoveFileExW(void *from, void *to, uint32_t flags) {
    if (from != &path_a || to != &path_b || !live_a || !live_b || flags != 1) { ++bad; }
    return result(4);
}

int64_t CreateFileW(void *path, uint32_t access, uint32_t share, int64_t security,
                    uint32_t disposition, uint32_t flags, int64_t template_handle) {
    if (path != &path_a || !live_a || access != expected_access ||
        disposition != expected_disposition || share != 7 || security ||
        flags != 128 || template_handle) { ++bad; }
    return result(5) ? INT64_C(4294967297) : -1;
}

int32_t GetFileAttributesExW(void *path, int32_t level, FileAttributeData *data) {
    if (path != &path_a || !live_a || level || !data) { ++bad; }
    if (!result(6)) { return 0; }
    *data = attributes;
    return 1;
}

void zc_host_win_stat_write(int64_t out, int64_t mode, int64_t size,
                            int64_t seconds, int64_t nanoseconds) {
    if (out != 10 || stat_written || live_a || live_b) { ++bad; }
    ++stat_written;
    stat_result[0] = mode;
    stat_result[1] = size;
    stat_result[2] = seconds;
    stat_result[3] = nanoseconds;
}

uint32_t GetCurrentDirectoryW(uint32_t count, void *path) {
    ++cwd_calls;
    if (cwd_calls == 1) {
        if (count || path) { ++bad; }
        return cwd_need;
    }
    if (cwd_calls != 2 || count != cwd_need || path != &path_a || !live_a) { ++bad; }
    return cwd_got;
}

void *zc_host_win_alloc_wide(uint32_t count) {
    if (compare_mode) {
        ++acquired;
        ++full_allocated;
        if (count != 8 || full_allocated > 2) { ++bad; }
        if (full_allocated == full_fail_alloc) { return 0; }
        if (full_allocated == 1) { full_live_a = 1; return &full_a; }
        full_live_b = 1; return &full_b;
    }
    if (count != cwd_need || !count || live_a || cwd_calls != 1) { ++bad; }
    ++acquired;
    if (!cwd_alloc_ok) { return 0; }
    live_a = 1;
    return &path_a;
}

uint32_t GetFullPathNameW(void *path, uint32_t count, void *full, int64_t file_part) {
    ++full_calls;
    if (!compare_mode || (path != &path_a && path != &path_b) || !live_a || !live_b || file_part) { ++bad; }
    if (!count) {
        if (full) { ++bad; }
        return full_calls == full_fail_query ? 0 : 8;
    }
    if (count != 8 || (full != &full_a && full != &full_b) ||
        !(full_live_a || full_live_b)) { ++bad; }
    return full_calls == full_fail_fill ? 8 : 7;
}

int32_t zc_host_win_path_compare(void *a, void *b) {
    ++compared;
    if (a != &full_a || b != &full_b || !full_live_a || !full_live_b || compared != 1) { ++bad; }
    return compare_value;
}

void *zc_host_win_utf8_from_wide(void *path) {
    ++cwd_converted;
    if (path != &path_a || !live_a || cwd_calls != 2 || cwd_converted != 1) { ++bad; }
    return cwd_convert_ok ? &cwd_utf8 : 0;
}

uint32_t GetLastError(void) { return last_error; }

static int checked(int64_t got, int64_t want, unsigned a, unsigned r, unsigned c) {
    return got == want && acquired == a && released == r &&
           called == c && !live_a && !live_b && !bad;
}

int main(void) {
    reset(0);
    if (!checked(z_test_unlink(1), 0, 1, 1, 1)) { return 1; }
    reset(2);
    if (!checked(z_test_unlink(1), -2, 1, 1, 1)) { return 2; }
    reset(0);
    if (!checked(z_test_unlink(0), -22, 0, 0, 0)) { return 3; }
    reset(0);
    if (!checked(z_test_unlink(3), -22, 1, 0, 0)) { return 4; }
    reset(0);
    if (!checked(z_test_mkdir(1, 0755), 0, 1, 1, 2)) { return 5; }
    reset(183);
    if (!checked(z_test_mkdir(1, 0700), -17, 1, 1, 2)) { return 6; }
    reset(0);
    if (!checked(z_test_mkdir(0, 0755), -22, 0, 0, 0)) { return 7; }
    reset(0);
    if (!checked(z_test_chdir(1), 0, 1, 1, 3)) { return 8; }
    reset(5);
    if (!checked(z_test_chdir(1), -13, 1, 1, 3)) { return 9; }
    reset(0);
    if (!checked(z_test_chdir(3), -22, 1, 0, 0)) { return 10; }
    reset(0);
    if (!checked(z_test_rename(1, 2), 0, 2, 2, 4)) { return 11; }
    reset(5);
    if (!checked(z_test_rename(1, 2), -13, 2, 2, 4)) { return 12; }
    reset(0);
    if (!checked(z_test_rename(1, 3), -22, 2, 1, 0)) { return 13; }
    reset(0);
    if (!checked(z_test_rename(3, 2), -22, 2, 1, 0)) { return 14; }
    reset(0);
    if (!checked(z_test_rename(0, 2), -22, 0, 0, 0)) { return 15; }
    reset(0);
    expected_access = 2147483648u; expected_disposition = 3;
    if (!checked(z_test_open(1, 0), INT64_C(4294967297), 1, 1, 5)) { return 16; }
    reset(0);
    expected_access = 1073741824u; expected_disposition = 3;
    if (!checked(z_test_open(1, 1), INT64_C(4294967297), 1, 1, 5)) { return 17; }
    reset(0);
    expected_access = 3221225472u; expected_disposition = 3;
    if (!checked(z_test_open(1, 2), INT64_C(4294967297), 1, 1, 5)) { return 18; }
    reset(2);
    expected_access = 2147483648u; expected_disposition = 3;
    if (!checked(z_test_open(1, 0), -2, 1, 1, 5)) { return 19; }
    reset(0);
    if (!checked(z_test_open(1, 3), -22, 0, 0, 0)) { return 20; }
    reset(0);
    if (!checked(z_test_open(0, 0), -22, 0, 0, 0)) { return 21; }
    reset(0);
    if (!checked(z_test_open(3, 0), -22, 1, 0, 0)) { return 22; }
    reset(0);
    expected_access = 1073741824u; expected_disposition = 2;
    if (!checked(z_test_create(1, 0644), INT64_C(4294967297), 1, 1, 5)) { return 23; }
    reset(5);
    expected_access = 1073741824u; expected_disposition = 2;
    if (!checked(z_test_create(1, 0), -13, 1, 1, 5)) { return 24; }
    reset(0);
    if (!checked(z_test_create(0, 0), -22, 0, 0, 0)) { return 25; }
    reset(0);
    expected_access = 4; expected_disposition = 4;
    if (!checked(z_test_append(1, 0600), INT64_C(4294967297), 1, 1, 5)) { return 26; }
    reset(5);
    expected_access = 4; expected_disposition = 4;
    if (!checked(z_test_append(1, 0644), -13, 1, 1, 5)) { return 27; }
    reset(0);
    if (!checked(z_test_append(3, 0), -22, 1, 0, 0)) { return 28; }
    reset(0);
    expected_access = 1073741824u; expected_disposition = 1;
    if (!checked(z_test_exclusive(1), INT64_C(4294967297), 1, 1, 5)) { return 29; }
    reset(112);
    expected_access = 1073741824u; expected_disposition = 1;
    if (!checked(z_test_exclusive(1), -28, 1, 1, 5)) { return 30; }
    reset(112);
    expected_access = 1073741824u; expected_disposition = 2;
    if (!checked(z_test_create(1, 0), -5, 1, 1, 5)) { return 31; }
    reset(0);
    if (!checked(z_test_exclusive(0), -22, 0, 0, 0)) { return 32; }
    reset(0);
    if (!checked(z_test_exclusive(2), -22, 1, 0, 0)) { return 33; }
    reset(0);
    attributes.attributes = 16;
    attributes.size_high = 1;
    attributes.size_low = 2;
    attributes.write_high = (uint32_t)(UINT64_C(116444735999999999) >> 32);
    attributes.write_low = (uint32_t)UINT64_C(116444735999999999);
    if (!checked(z_test_stat(1, 10), 0, 1, 1, 6) || stat_written != 1 ||
        stat_result[0] != 16877 || stat_result[1] != INT64_C(4294967298) ||
        stat_result[2] != -1 || stat_result[3] != 999999900) { return 34; }
    reset(0);
    attributes.attributes = 128;
    attributes.size_low = 42;
    attributes.write_high = (uint32_t)(UINT64_C(116444736012345678) >> 32);
    attributes.write_low = (uint32_t)UINT64_C(116444736012345678);
    if (!checked(z_test_stat(1, 10), 0, 1, 1, 6) || stat_written != 1 ||
        stat_result[0] != 33188 || stat_result[1] != 42 ||
        stat_result[2] != 1 || stat_result[3] != 234567800) { return 35; }
    reset(0);
    attributes.write_high = UINT32_C(0x80000000);
    if (!checked(z_test_stat(1, 10), -22, 1, 1, 6) || stat_written) { return 36; }
    reset(2);
    if (!checked(z_test_stat(1, 10), -2, 1, 1, 6) || stat_written) { return 37; }
    reset(0);
    if (!checked(z_test_stat(0, 10), -22, 0, 0, 0) || stat_written) { return 38; }
    reset(0);
    if (!checked(z_test_stat(1, 0), -22, 0, 0, 0) || stat_written) { return 39; }
    reset(0);
    if (!checked(z_test_stat(3, 10), -22, 1, 0, 0) || stat_written) { return 40; }
    reset(0);
    if (zc_host_win_current_directory_utf8() || cwd_calls != 1 || acquired ||
        released || cwd_converted || bad) { return 41; }
    reset(0); cwd_need = 10; cwd_alloc_ok = 0;
    if (zc_host_win_current_directory_utf8() || cwd_calls != 1 || acquired != 1 ||
        released || cwd_converted || bad) { return 42; }
    reset(0); cwd_need = 10; cwd_got = 0;
    if (zc_host_win_current_directory_utf8() || cwd_calls != 2 || acquired != 1 ||
        released != 1 || cwd_converted || live_a || bad) { return 43; }
    reset(0); cwd_need = 10; cwd_got = 10;
    if (zc_host_win_current_directory_utf8() || cwd_calls != 2 || acquired != 1 ||
        released != 1 || cwd_converted || live_a || bad) { return 44; }
    reset(0); cwd_need = 10; cwd_got = 12;
    if (zc_host_win_current_directory_utf8() || cwd_calls != 2 || acquired != 1 ||
        released != 1 || cwd_converted || live_a || bad) { return 45; }
    reset(0); cwd_need = 10; cwd_got = 9; cwd_convert_ok = 0;
    if (zc_host_win_current_directory_utf8() || cwd_calls != 2 || acquired != 1 ||
        released != 1 || cwd_converted != 1 || live_a || bad) { return 46; }
    reset(0); cwd_need = 10000; cwd_got = 9999;
    if (zc_host_win_current_directory_utf8() != &cwd_utf8 || cwd_calls != 2 || acquired != 1 ||
        released != 1 || cwd_converted != 1 || live_a || bad) { return 47; }
    reset(0); compare_mode = 1;
    if (zc_host_win_same_path("path a", "path b") != 1 || full_calls != 4 || compared != 1 ||
        acquired != 4 || released != 4 || live_a || live_b || full_live_a || full_live_b || bad) { return 48; }
    reset(0); compare_mode = 1; compare_value = -1;
    if (zc_host_win_same_path("path a", "path b") != 0 || full_calls != 4 || compared != 1 ||
        acquired != 4 || released != 4 || live_a || live_b || full_live_a || full_live_b || bad) { return 49; }
    reset(0); compare_mode = 1;
    if (zc_host_win_same_path(NULL, "path b") != -1 || full_calls || acquired || released || compared || bad) { return 50; }
    reset(0); compare_mode = 1;
    if (zc_host_win_same_path("path a", "invalid path") != -1 || full_calls || acquired != 2 ||
        released != 1 || compared || live_a || live_b || bad) { return 51; }
    reset(0); compare_mode = 1; full_fail_query = 1;
    if (zc_host_win_same_path("path a", "path b") != -1 || full_calls != 3 || compared ||
        acquired != 3 || released != 3 || live_a || live_b || full_live_a || full_live_b || bad) { return 52; }
    reset(0); compare_mode = 1; full_fail_alloc = 2;
    if (zc_host_win_same_path("path a", "path b") != -1 || full_calls != 3 || compared ||
        acquired != 4 || released != 3 || live_a || live_b || full_live_a || full_live_b || bad) { return 53; }
    reset(0); compare_mode = 1; full_fail_fill = 2;
    if (zc_host_win_same_path("path a", "path b") != -1 || full_calls != 4 || compared ||
        acquired != 4 || released != 4 || live_a || live_b || full_live_a || full_live_b || bad) { return 54; }

    return 0;
}

#endif
