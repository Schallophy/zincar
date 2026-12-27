/* Foreign adapter contract for the production Windows path operations.
 * No access to files: tokens represent converter-owned paths. Deliberately
 * overwrite last error upon release to verify it was captured beforehand. */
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

static void reset(uint32_t error) {
    acquired = released = called = bad = live_a = live_b = 0;
    error_code = error;
    last_error = 0;
    expected_access = expected_disposition = stat_written = 0;
    memset(&attributes, 0, sizeof(attributes));
    memset(stat_result, 0, sizeof(stat_result));
    cwd_need = cwd_got = cwd_calls = cwd_converted = 0;
    cwd_alloc_ok = cwd_convert_ok = 1;
}

void *zc_host_win_path_acquire(int64_t path) {
    ++acquired;
    if (path == 1 && !live_a) { live_a = 1; return &path_a; }
    if (path == 2 && !live_b) { live_b = 1; return &path_b; }
    return 0;
}

void *zc_host_win_path_acquire_text(const char *path) {
    return zc_host_win_path_acquire(path && strcmp(path, "valid path") == 0 ? 1 : 3);
}

void zc_host_win_path_release(void *path) {
    if (path == &path_a && live_a) { live_a = 0; ++released; }
    else if (path == &path_b && live_b) { live_b = 0; ++released; }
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
    if (count != cwd_need || !count || live_a || cwd_calls != 1) { ++bad; }
    ++acquired;
    if (!cwd_alloc_ok) { return 0; }
    live_a = 1;
    return &path_a;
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

    return 0;
}
