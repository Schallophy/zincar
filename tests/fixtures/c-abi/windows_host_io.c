/* Real Win32 I/O on Windows; deterministic foreign adapters elsewhere. */
#include <stdint.h>
#include <stddef.h>
#include <string.h>

extern int64_t z_test_write_handle(int64_t, int64_t, int64_t);
extern int64_t z_test_write_fd(int64_t, int64_t, int64_t);
extern int64_t z_test_read_fd(int64_t, int64_t, int64_t);

#ifdef _WIN32
#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <stdio.h>
#include <wchar.h>

void *zc_host_win_borrow_buffer(int64_t raw, int64_t capacity,
                                int64_t offset, int64_t count) {
    if (capacity < 0 || offset < 0 || offset > capacity ||
        count < 0 || count > capacity - offset || raw == 0) { return NULL; }
    return (unsigned char *)(uintptr_t)raw + (size_t)offset;
}

int main(void) {
    wchar_t path[80];
    if (swprintf(path, sizeof(path) / sizeof(path[0]), L"out/host-io-%lu.tmp",
                 (unsigned long)GetCurrentProcessId()) < 0) { return 1; }
    HANDLE handle = CreateFileW(path, GENERIC_READ | GENERIC_WRITE,
                                FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE,
                                NULL, CREATE_NEW, FILE_ATTRIBUTE_NORMAL, NULL);
    if (handle == INVALID_HANDLE_VALUE) { return 2; }
    int64_t fd = (int64_t)(uintptr_t)handle;
    char data[] = "abcde";
    char readback[5] = {0};
    int status = 0;
    if (z_test_write_fd(fd, (int64_t)(uintptr_t)data, 3) != 3 ||
        z_test_write_handle(fd, (int64_t)(uintptr_t)(data + 3), 2) != 2) { status = 3; goto done; }
    if (z_test_write_handle(fd, 0, 0) != 0 ||
        z_test_write_fd(fd, 0, 1) != -14 || z_test_write_fd(-1, 0, 0) != -9 ||
        z_test_write_fd(fd, (int64_t)(uintptr_t)data, INT64_C(4294967296)) != -22) {
        status = 4; goto done;
    }
    LARGE_INTEGER zero;
    zero.QuadPart = 0;
    if (!SetFilePointerEx(handle, zero, NULL, FILE_BEGIN)) { status = 5; goto done; }
    if (z_test_read_fd(fd, (int64_t)(uintptr_t)readback, 5) != 5 ||
        memcmp(readback, data, 5) != 0 ||
        z_test_read_fd(fd, (int64_t)(uintptr_t)readback, 1) != 0) { status = 6; goto done; }
    if (z_test_read_fd(fd, 0, 1) != -14 ||
        z_test_read_fd(-1, 0, 0) != -9 ||
        z_test_read_fd(fd, (int64_t)(uintptr_t)readback, INT64_C(4294967296)) != -22) {
        status = 7; goto done;
    }
done:
    if (!CloseHandle(handle) && !status) { status = 8; }
    if (!DeleteFileW(path) && !status) { status = 9; }
    return status;
}
#else

static int buffer_token;
static uint32_t last_error, std_which;
static int64_t std_handle, expected_handle, expected_capacity, offset;
static uint32_t max_write, read_count, next_chunk, error_code;
static unsigned bad, borrowed, reads, writes, std_calls;
static int write_zero, write_overreport, read_overreport;

static void reset(int64_t cap) {
    last_error = std_which = 0;
    std_handle = expected_handle = 42;
    expected_capacity = cap;
    offset = 0;
    max_write = UINT32_MAX; read_count = next_chunk = error_code = 0;
    bad = borrowed = reads = writes = std_calls = 0;
    write_zero = write_overreport = read_overreport = 0;
}
void *zc_host_win_borrow_buffer(int64_t raw, int64_t capacity,
                                int64_t off, int64_t count) {
    ++borrowed;
    if (capacity != expected_capacity || off != offset || off < 0 ||
        off > capacity || count < 0 || count > capacity - off ||
        (raw != 11 && !(raw == 0 && capacity == 0))) { ++bad; return NULL; }
    next_chunk = (uint32_t)count;
    return raw ? &buffer_token : NULL;
}
int64_t GetStdHandle(uint32_t which) {
    ++std_calls; std_which = which;
    return std_handle;
}
uint32_t GetLastError(void) { return last_error; }

int32_t WriteFile(int64_t handle, void *buffer, uint32_t count, uint32_t *wrote,
                  int64_t overlapped) {
    ++writes;
    if (handle != expected_handle || buffer != &buffer_token || count != next_chunk ||
        !count || count > 1073741824u || !wrote || overlapped) { ++bad; return 0; }
    last_error = error_code;
    if (error_code) { return 0; }
    if (write_zero) { *wrote = 0; return 1; }
    if (write_overreport) { *wrote = count + 1; return 1; }
    *wrote = count < max_write ? count : max_write;
    offset += *wrote;
    return 1;
}
int32_t ReadFile(int64_t handle, void *buffer, uint32_t count, uint32_t *got,
                 int64_t overlapped) {
    ++reads;
    if (handle != expected_handle || (count && buffer != &buffer_token) ||
        count != next_chunk || !got || overlapped) { ++bad; return 0; }
    last_error = error_code;
    if (error_code) { return 0; }
    *got = read_overreport ? count + 1 : read_count;
    return 1;
}

int main(void) {
    reset(5); max_write = 2;
    if (z_test_write_handle(42, 11, 5) != 5 || writes != 3 ||
        borrowed != 3 || offset != 5 || bad) { return 1; }
    reset(INT64_C(1073741824) + 7);
    if (z_test_write_handle(42, 11, expected_capacity) != expected_capacity ||
        writes != 2 || borrowed != 2 || offset != expected_capacity || bad) { return 2; }
    reset(5); error_code = 5;
    if (z_test_write_handle(42, 11, 5) != -13 || writes != 1 || bad) { return 3; }
    reset(5); write_zero = 1;
    if (z_test_write_handle(42, 11, 5) != -5 || writes != 1 || bad) { return 4; }
    reset(5); write_overreport = 1;
    if (z_test_write_handle(42, 11, 5) != -5 || writes != 1 || bad) { return 5; }
    reset(0);
    if (z_test_write_handle(42, 0, 0) != 0 || writes || borrowed || bad) { return 6; }
    reset(5);
    if (z_test_write_handle(-1, 11, 5) != -9 || writes || borrowed || bad) { return 7; }
    reset(5);
    if (z_test_write_handle(42, 0, 5) != -14 || writes || borrowed || bad) { return 8; }
    reset(5);
    if (z_test_write_fd(1, 11, 5) != 5 || std_calls != 1 ||
        std_which != UINT32_C(4294967285) || writes != 1 || bad) { return 9; }
    reset(5);
    if (z_test_write_fd(2, 11, 5) != 5 || std_calls != 1 ||
        std_which != UINT32_C(4294967284) || bad) { return 10; }
    reset(5);
    if (z_test_write_fd(-1, 11, 5) != -9 || std_calls || borrowed || bad) { return 11; }
    reset(5);
    if (z_test_write_fd(42, 11, INT64_C(4294967296)) != -22 || borrowed || bad) { return 12; }
    reset(5); read_count = 3;
    if (z_test_read_fd(0, 11, 5) != 3 || std_calls != 1 ||
        std_which != UINT32_C(4294967286) || reads != 1 || borrowed != 1 || bad) { return 13; }
    reset(5); error_code = 109;
    if (z_test_read_fd(42, 11, 5) != 0 || reads != 1 || bad) { return 14; }
    reset(5); error_code = 38;
    if (z_test_read_fd(42, 11, 5) != 0 || reads != 1 || bad) { return 15; }
    reset(5); error_code = 6;
    if (z_test_read_fd(42, 11, 5) != -9 || reads != 1 || bad) { return 16; }
    reset(5); read_overreport = 1;
    if (z_test_read_fd(42, 11, 5) != -5 || reads != 1 || bad) { return 17; }
    reset(0);
    if (z_test_read_fd(42, 0, 0) != 0 || reads != 1 || borrowed != 1 || bad) { return 18; }
    reset(5); std_handle = -1;
    if (z_test_read_fd(0, 11, 5) != -9 || std_calls != 1 || reads || borrowed || bad) { return 19; }
    reset(5);
    if (z_test_read_fd(42, 0, 5) != -14 || reads || borrowed || bad) { return 20; }
    reset(5);
    if (z_test_read_fd(42, 11, -1) != -22 || reads || borrowed || bad) { return 21; }
    return 0;
}
#endif
