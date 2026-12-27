/* Foreign adapter contract for the production Windows path operations.
 * No access to files: tokens represent converter-owned paths. Deliberately
 * overwrite last error upon release to verify it was captured beforehand. */
#include <stdint.h>
#include <string.h>

extern int64_t z_test_unlink(int64_t);
extern int64_t z_test_mkdir(int64_t, int64_t);
extern int64_t z_test_chdir(int64_t);
extern int64_t z_test_rename(int64_t, int64_t);
extern int64_t z_test_open(int64_t, int64_t);
extern int64_t z_test_create(int64_t, int64_t);
extern int64_t z_test_append(int64_t, int64_t);
extern int64_t z_test_exclusive(int64_t);

static int path_a, path_b;
static unsigned acquired, released, called, bad;
static unsigned live_a, live_b;
static uint32_t error_code, last_error;
static uint32_t expected_access, expected_disposition;

static void reset(uint32_t error) {
    acquired = released = called = bad = live_a = live_b = 0;
    error_code = error;
    last_error = 0;
    expected_access = expected_disposition = 0;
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
    return 0;
}
