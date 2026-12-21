/* C scalar integer/floating and f32/f64 conversions in the supported subset. */
#include <stdint.h>

static float f32_from_i64(int64_t x) { return (float)x; }
static double f64_from_i64(int64_t x) { return (double)x; }
static float f32_from_u64(uint64_t x) { return (float)x; }
static double f64_from_u64(uint64_t x) { return (double)x; }
static int64_t f32_to_i64(float x) { return (int64_t)x; }
static int64_t f64_to_i64(double x) { return (int64_t)x; }
static uint64_t f32_to_u64(float x) { return (uint64_t)x; }
static uint64_t f64_to_u64(double x) { return (uint64_t)x; }
static float f64_narrow(double x) { return (float)x; }
static double f32_widen(float x) { return (double)x; }
static int truth32(float x) { return x ? 1 : 0; }
static int truth64(double x) { return x ? 1 : 0; }
static int bool_from_f32(float x) { return (_Bool)x; }
static int bool_from_f64(double x) { return (_Bool)x; }

int main(void) {
    int8_t s8 = -123;
    uint8_t u8 = 250;
    int16_t s16 = -30000;
    uint16_t u16 = 65000;
    int32_t s32 = -2000000000;
    uint32_t u32 = 4000000000u;
    if (f32_from_i64(s8) != -123.0f) return 1;
    if (f64_from_i64(u8) != 250.0) return 2;
    if (f32_from_i64(s16) != -30000.0f) return 3;
    if (f64_from_i64(u16) != 65000.0) return 4;
    if (f32_from_i64(s32) != -2000000000.0f) return 5;
    if (f64_from_i64(u32) != 4000000000.0) return 6;

    /* Signed 64-bit rounding to nearest-even in binary32/binary64. */
    if (f32_from_i64(16777217) != 16777216.0f) return 7;
    if (f32_from_i64(16777219) != 16777220.0f) return 8;
    if (f32_from_i64(-16777217) != -16777216.0f) return 9;
    if (f64_from_i64(9007199254740993LL) != 9007199254740992.0) return 10;
    if (f64_from_i64(9007199254740995LL) != 9007199254740996.0) return 11;
    if (f64_from_i64(-9007199254740993LL) != -9007199254740992.0) return 12;
    if (f32_from_i64(0x7fffffffffffffffLL) != 0x1p63f) return 13;
    if (f64_from_i64(0x7fffffffffffffffLL) != 0x1p63) return 14;
    if (f32_from_i64((int64_t)0x8000000000000000ULL) != -0x1p63f) return 15;
    if (f64_from_i64((int64_t)0x8000000000000000ULL) != -0x1p63) return 16;

    /* Unsigned 64-bit conversions, including values >= 2^63. */
    if (f32_from_u64(0xffffffffffffffffULL) != 0x1p64f) return 17;
    if (f64_from_u64(0xffffffffffffffffULL) != 0x1p64) return 18;
    if (f32_from_u64(0x8000000000000000ULL) != 0x1p63f) return 19;
    if (f64_from_u64(0x8000000000000000ULL) != 0x1p63) return 20;
    if (f32_from_u64(0x8000000000000001ULL) != 0x1p63f) return 21;
    if (f64_from_u64(0x8000000000000001ULL) != 0x1p63) return 22;
    if (f64_from_u64(0x8000000000000800ULL) != 0x1.0000000000001p63) return 23;
    if (f32_from_u64(0x0000000000000001ULL) != 1.0f) return 24;
    if (f64_from_u64(0x0000000000000001ULL) != 1.0) return 25;
    if (f64_from_u64(0x0020000000000002ULL) != 0x1.0000000000001p53) return 26;

    /* Truncation toward zero and range edges for float -> integer. */
    if (f32_to_i64(3.5f) != 3 || f32_to_i64(-3.5f) != -3) return 27;
    if (f32_to_i64(0.75f) != 0 || f32_to_i64(-0.75f) != 0) return 28;
    if (f32_to_i64(0x1.fffffep+62f) != 9223371487098961920LL) return 30;
    if (f32_to_i64(-0x1p63f) != (int64_t)0x8000000000000000ULL) return 31;
    if (f64_to_i64(3.99) != 3 || f64_to_i64(-3.99) != -3) return 32;
    if (f64_to_i64(0x1.fffffffffffffp+62) != 0x7ffffffffffffc00LL) return 33;
    if (f64_to_i64(-0x1p63) != (int64_t)0x8000000000000000ULL) return 34;
    if (f32_to_u64(0x1p63f) != 0x8000000000000000ULL) return 35;
    if (f32_to_u64(0x1.fffffep+63f) != 18446742974197923840ULL) return 36;
    if (f64_to_u64(0x1p63) != 0x8000000000000000ULL) return 37;
    if (f64_to_u64(0x1.fffffffffffffp+63) != 18446744073709549568ULL) return 38;
    if (f32_to_u64(2.9f) != 2 || f64_to_u64(2.9) != 2) return 39;

    /* Float width conversion and boolean conversion. */
    if (f64_narrow(0.1) != 0.1f) return 40;
    if (f32_widen(0.1f) != (double)0.1f) return 41;
    if (f64_narrow(0x1p-150) != 0.0f) return 42;
    if (f64_narrow(0x1.000001p0) != 0x1p0f) return 43;
    if (f32_widen(0x1.fffffep+127f) != 0x1.fffffep+127) return 44;
    if (truth32(0.0f) || truth32(-0.0f) || !truth32(0x1p-149f)) return 45;
    if (truth64(0.0) || truth64(-0.0) || !truth64(0x1p-1074)) return 46;
    if (bool_from_f32(0.0f) || !bool_from_f32(0x1p-149f)) return 47;
    if (bool_from_f64(-0.0) || !bool_from_f64(-0x1p-1074)) return 48;
    double inf = 1e400;
    double nan = inf - inf;
    if (!bool_from_f64(nan) || !bool_from_f32((float)nan)) return 49;
    if (!truth64(nan) || !truth32((float)nan)) return 50;
    _Bool b = 1;
    if ((float)b != 1.0f || (double)b != 1.0) return 51;
    b = 0;
    if ((float)b != 0.0f || (double)b != 0.0) return 52;

    return 0;
}
