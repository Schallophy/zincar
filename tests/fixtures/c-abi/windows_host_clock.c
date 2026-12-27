/* Test the production scalar and clock operations via deterministic foreign
 * functions. No sleep or system clock dependency in the acceptance cases. */
#include <stdint.h>
#include <stddef.h>

extern int64_t z_test_pid(void);
extern int64_t z_test_sleep(int64_t);
extern int64_t z_test_monotonic(void);
extern int64_t z_test_realtime(int64_t);

static uint32_t pid_value, slept;
static unsigned pid_calls, sleep_calls, freq_calls, count_calls, realtime_calls, wrote, bad;
static int64_t frequency, counter;
static int freq_ok, count_ok;
static uint64_t realtime_value, written_value;
typedef struct { uint32_t low, high; } FileTime;
_Static_assert(sizeof(FileTime) == 8, "FILETIME size");
_Static_assert(offsetof(FileTime, high) == 4, "FILETIME high offset");

static void reset(void) {
    pid_value = slept = 0;
    pid_calls = sleep_calls = freq_calls = count_calls = realtime_calls = wrote = bad = 0;
    frequency = counter = 0;
    freq_ok = count_ok = 1;
    realtime_value = written_value = 0;
}

uint32_t GetCurrentProcessId(void) { ++pid_calls; return pid_value; }
void Sleep(uint32_t ms) { ++sleep_calls; slept = ms; }
int32_t QueryPerformanceFrequency(int64_t *value) {
    ++freq_calls;
    if (!value) { ++bad; return 0; }
    if (freq_ok) { *value = frequency; }
    return freq_ok;
}
int32_t QueryPerformanceCounter(int64_t *value) {
    ++count_calls;
    if (!value || freq_calls != 1) { ++bad; return 0; }
    if (count_ok) { *value = counter; }
    return count_ok;
}
void GetSystemTimePreciseAsFileTime(FileTime *value) {
    ++realtime_calls;
    if (!value) { ++bad; return; }
    value->low = (uint32_t)realtime_value;
    value->high = (uint32_t)(realtime_value >> 32);
}
void zc_host_win_realtime_write(int64_t out, uint64_t value) {
    if (out != 10 || realtime_calls != 1 || wrote) { ++bad; }
    ++wrote;
    written_value = value;
}

static int compare_counter(int64_t got) {
    const uint64_t f = (uint64_t)frequency;
    const uint64_t c = (uint64_t)counter;
    const uint64_t expected = (c / f) * UINT64_C(1000000000) +
                              ((c % f) * UINT64_C(1000000000)) / f;
    return (uint64_t)got == expected && freq_calls == 1 && count_calls == 1 && !bad;
}

int main(void) {
    reset(); pid_value = UINT32_MAX;
    if (z_test_pid() != INT64_C(4294967295) || pid_calls != 1) { return 1; }
    reset();
    if (z_test_sleep(1) || sleep_calls != 1 || slept != 1) { return 2; }
    reset();
    if (z_test_sleep(60000) || sleep_calls != 1 || slept != 60000) { return 3; }
    reset();
    if (z_test_sleep(60001) != -22 || sleep_calls) { return 4; }
    if (z_test_sleep(0) != -22 || sleep_calls) { return 5; }
    if (z_test_sleep(-1) != -22 || sleep_calls) { return 6; }
    reset(); freq_ok = 0;
    if (z_test_monotonic() != -5 || freq_calls != 1 || count_calls || bad) { return 7; }
    reset(); frequency = 0;
    if (z_test_monotonic() != -5 || freq_calls != 1 || count_calls || bad) { return 8; }
    reset(); frequency = -1;
    if (z_test_monotonic() != -5 || freq_calls != 1 || count_calls || bad) { return 9; }
    reset(); frequency = 1000; count_ok = 0;
    if (z_test_monotonic() != -5 || freq_calls != 1 || count_calls != 1 || bad) { return 10; }
    reset(); frequency = 1000; counter = 1250;
    if (!compare_counter(z_test_monotonic())) { return 11; }
    reset(); frequency = 3; counter = 7;
    if (!compare_counter(z_test_monotonic())) { return 12; }
    reset(); frequency = INT64_MAX; counter = INT64_MAX - 1;
    if (!compare_counter(z_test_monotonic())) { return 13; }
    reset(); frequency = 1; counter = INT64_MAX;
    if (!compare_counter(z_test_monotonic())) { return 14; }
    reset(); frequency = 1000; counter = -1;
    if (!compare_counter(z_test_monotonic())) { return 15; }
    reset();
    if (z_test_realtime(0) != -14 || realtime_calls || wrote || bad) { return 16; }
    reset(); realtime_value = UINT64_C(0x1122334455667788);
    if (z_test_realtime(10) != 8 || realtime_calls != 1 || wrote != 1 ||
        written_value != realtime_value || bad) { return 17; }
    reset(); realtime_value = UINT64_MAX;
    if (z_test_realtime(10) != 8 || realtime_calls != 1 || wrote != 1 ||
        written_value != realtime_value || bad) { return 18; }
    return 0;
}
