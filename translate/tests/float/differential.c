/* Bit-exact differential checks for the translated C scalar float/double
   subset. Without FLOAT_REF_MAIN this translation unit defines only the
   translated functions; translate/tests/run.sh translates those entries and
   compiles its generated Zincar root against the C reference checksum.
   With FLOAT_REF_MAIN the same functions are compiled as C99 and driven
   with Clang -O2 -ffp-contract=off to produce the reference bit checksum. */
#include <stdint.h>

float diff_f32_arith(int64_t op, float a, float b) {
    switch (op) {
        case 1: return a + b;
        case 2: return a - b;
        case 3: return a * b;
        case 4: return (b == 0.0f) ? a : (a / b);
        case 5: return -a;
        case 6: return a * a + b * b;
        case 7: return (a + b) * (a - b);
        case 8: return +a;
        default: return a;
    }
}

double diff_f64_arith(int64_t op, double a, double b) {
    switch (op) {
        case 1: return a + b;
        case 2: return a - b;
        case 3: return a * b;
        case 4: return (b == 0.0) ? a : (a / b);
        case 5: return -a;
        case 6: return a * a + b * b;
        case 7: return (a + b) * (a - b);
        case 8: return +a;
        default: return a;
    }
}

int64_t diff_f32_pred(int64_t op, float a, float b) {
    switch (op) {
        case 0: return a == b;
        case 1: return a != b;
        case 2: return a < b;
        case 3: return a <= b;
        case 4: return a > b;
        case 5: return a >= b;
        case 6: return a && b;
        case 7: return a || b;
        case 8: return !a;
        case 9: if (a) { return 1; } else { return 0; }
        case 10: return (a && (b || !a)) || (b && (a || !b));
        default: return 0;
    }
}

int64_t diff_f64_pred(int64_t op, double a, double b) {
    switch (op) {
        case 0: return a == b;
        case 1: return a != b;
        case 2: return a < b;
        case 3: return a <= b;
        case 4: return a > b;
        case 5: return a >= b;
        case 6: return a && b;
        case 7: return a || b;
        case 8: return !a;
        case 9: if (a) { return 1; } else { return 0; }
        case 10: return (a && (b || !a)) || (b && (a || !b));
        default: return 0;
    }
}

float diff_f32_select(float c, float a, float b) { return c ? a : b; }
double diff_f64_select(double c, double a, double b) { return c ? a : b; }

static int64_t diff_side_calls = 0;
static double diff_bump_d(double v) {
    diff_side_calls = diff_side_calls + 1;
    return v;
}
static float diff_bump_f(float v) {
    diff_side_calls = diff_side_calls + 1;
    return v;
}

int64_t diff_float_short_circuit(float a, float b) {
    int64_t before = diff_side_calls;
    int64_t n = 0;
    if (a && diff_bump_d(1.0)) { n = n + 1; }
    if (a || diff_bump_d(1.0)) { n = n + 2; }
    if (!a && diff_bump_f(b)) { n = n + 4; }
    if (!a || diff_bump_f(1.0f)) { n = n + 8; }
    if ((a && (b || diff_bump_d(1.0))) || diff_bump_d(1.0)) { n = n + 16; }
    if (!(a && b) && (a || b)) { n = n + 32; }
    return n * 64 + (diff_side_calls - before);
}

int64_t diff_float_while_count(float x) {
    int64_t n = 0;
    while (x) {
        n = n + 1;
        if (n > 4) { break; }
        x = x - 1.0f;
    }
    return n;
}

int64_t diff_float_do_count(double x) {
    int64_t n = 0;
    do {
        n = n + 1;
        if (n > 4) { break; }
        x = x - x;
    } while (x);
    return n;
}

int64_t diff_float_for_count(float x) {
    int64_t n = 0;
    for (; x; x = x + 1.0f) {
        n = n + 1;
        if (n > 4) { break; }
    }
    return n;
}

float diff_f32_from_i64(int64_t x) { return (float)x; }
double diff_f64_from_i64(int64_t x) { return (double)x; }
float diff_f32_from_u64(uint64_t x) { return (float)x; }
double diff_f64_from_u64(uint64_t x) { return (double)x; }
int64_t diff_f32_to_i64(float x) { return (int64_t)x; }
int64_t diff_f64_to_i64(double x) { return (int64_t)x; }
uint64_t diff_f32_to_u64(float x) { return (uint64_t)x; }
uint64_t diff_f64_to_u64(double x) { return (uint64_t)x; }
float diff_f32_from_f64(double x) { return (float)x; }
double diff_f64_from_f32(float x) { return (double)x; }
int64_t diff_f32_truth(float x) { return x ? 1 : 0; }
int64_t diff_f64_truth(double x) { return x ? 1 : 0; }
int64_t diff_f32_bool_cast(float x) { return (_Bool)x; }
int64_t diff_f64_bool_cast(double x) { return (_Bool)x; }

float diff_f32_constant(int64_t i) {
    switch (i) {
        case 0: return 0.0f;
        case 1: return -0.0f;
        case 2: return 0.1f;
        case 3: return 0x1.fffffep+127f;
        case 4: return 0x1p-149f;
        case 5: return 0x1p-126f;
        case 6: return 1e-50f;
        case 7: return 3.4028236e38f;
        case 8: return 0x1.000002p0f;
        case 9: return 0x1.fffffep+23f;
        default: return -1.5f;
    }
}

double diff_f64_constant(int64_t i) {
    switch (i) {
        case 0: return 0.0;
        case 1: return -0.0;
        case 2: return 0.1;
        case 3: return 0x1.fffffffffffffp+1023;
        case 4: return 0x1p-1074;
        case 5: return 0x1p-1022;
        case 6: return 1e-400;
        case 7: return 1e400;
        case 8: return 0x1.0000000000001p0;
        case 9: return 0x1.fffffffffffffp+52;
        case 10: return 1.00000000000000011102230246251565404236316680908203125;
        case 11: return -0x1.fffffffffffffp+1023;
        default: return -1.5;
    }
}

#ifdef FLOAT_REF_MAIN
#include <stdio.h>
#include <string.h>

static float ref_f32_from_bits(uint32_t u) {
    float f;
    memcpy(&f, &u, sizeof f);
    return f;
}
static uint32_t ref_f32_to_bits(float f) {
    uint32_t u;
    memcpy(&u, &f, sizeof u);
    return u;
}
static double ref_f64_from_bits(uint64_t u) {
    double d;
    memcpy(&d, &u, sizeof d);
    return d;
}
static uint64_t ref_f64_to_bits(double d) {
    uint64_t u;
    memcpy(&u, &d, sizeof u);
    return u;
}
static uint64_t ref_mix(uint64_t h, uint64_t x) {
    return (h ^ x) * 1099511628211ULL;
}
static uint32_t ref_norm32(uint32_t b) {
    if ((b & 0x7f800000u) == 0x7f800000u && (b & 0x007fffffu) != 0u)
        return 0x7fc00000u;
    return b;
}
static uint64_t ref_norm64(uint64_t b) {
    if ((b & 0x7ff0000000000000ULL) == 0x7ff0000000000000ULL &&
        (b & 0x000fffffffffffffULL) != 0ULL)
        return 0x7ff8000000000000ULL;
    return b;
}

int main(void) {
    static const uint32_t p32[15] = {
        0x00000000u, 0x80000000u, 0x3f800000u, 0xbf800000u, 0x3f000000u,
        0x7f7fffffu, 0xff7fffffu, 0x00000001u, 0x007fffffu, 0x00800000u,
        0x7f800000u, 0xff800000u, 0x7fc12345u, 0xffc00000u, 0x40000000u
    };
    static const uint64_t p64[12] = {
        0x0000000000000000ULL, 0x8000000000000000ULL, 0x3ff0000000000000ULL,
        0xbff0000000000000ULL, 0x7fefffffffffffffULL, 0xffefffffffffffffULL,
        0x0000000000000001ULL, 0x000fffffffffffffULL, 0x0010000000000000ULL,
        0x7ff0000000000000ULL, 0xfff0000000000000ULL, 0x7ff8000000000142ULL
    };
    static const int64_t si[8] = {
        0, 1, -1, 16777217, -16777219, 9007199254740993LL,
        9223372036854775807LL, (-9223372036854775807LL - 1)
    };
    static const uint64_t su[15] = {
        0ULL, 1ULL, 2ULL, 16777215ULL, 16777216ULL, 16777217ULL, 16777219ULL,
        9007199254740993ULL, 9007199254740995ULL,
        0x7fffffffffffffffULL, 0x8000000000000000ULL, 0x8000000000000001ULL,
        0x8000000000000400ULL, 0x8000000000000800ULL, 0xffffffffffffffffULL
    };
    static const uint32_t f32_i64_bits[11] = {
        0x00000000u, 0x80000000u, 0x3f400000u, 0xbf400000u, 0x40600000u,
        0xc0600000u, 0x00000001u, 0x80000001u, 0xdf000000u, 0x5effffffu,
        0x4b7fffffu
    };
    static const uint64_t f64_i64_bits[10] = {
        0x0000000000000000ULL, 0x8000000000000000ULL, 0x3fe0000000000000ULL,
        0xbfe0000000000000ULL, 0x400c000000000000ULL, 0xc00c000000000000ULL,
        0x0000000000000001ULL, 0x8000000000000001ULL, 0xc3e0000000000000ULL,
        0x43dfffffffffffffULL
    };
    static const uint32_t f32_u64_bits[8] = {
        0x00000000u, 0x80000000u, 0x40200000u, 0x40333333u,
        0x5e800000u, 0x5f000000u, 0x5f000001u, 0x5f7fffffu
    };
    static const uint64_t f64_u64_bits[8] = {
        0x0000000000000000ULL, 0x8000000000000000ULL, 0x4000000000000000ULL,
        0x4007333333333333ULL, 0x43d0000000000000ULL, 0x43e0000000000000ULL,
        0x43e0000000000001ULL, 0x43efffffffffffffULL
    };
    uint64_t h = 14695981039346656037ULL;
    for (int i = 0; i < 15; ++i) {
        float a = ref_f32_from_bits(p32[i]);
        for (int j = 0; j < 15; ++j) {
            float b = ref_f32_from_bits(p32[j]);
            for (int64_t op = 1; op <= 8; ++op)
                h = ref_mix(h, ref_norm32(ref_f32_to_bits(diff_f32_arith(op, a, b))));
            for (int64_t op = 0; op <= 10; ++op)
                h = ref_mix(h, (uint64_t)diff_f32_pred(op, a, b));
            h = ref_mix(h, (uint64_t)diff_float_short_circuit(a, b));
        }
        h = ref_mix(h, ref_norm32(ref_f32_to_bits(
            diff_f32_select(a, a, ref_f32_from_bits(p32[(i + 1) % 15])))));
        h = ref_mix(h, ref_norm64(ref_f64_to_bits(diff_f64_from_f32(a))));
        h = ref_mix(h, (uint64_t)diff_float_while_count(a));
        h = ref_mix(h, (uint64_t)diff_float_for_count(a));
        h = ref_mix(h, (uint64_t)diff_f32_truth(a));
        h = ref_mix(h, (uint64_t)diff_f32_bool_cast(a));
    }
    for (int i = 0; i < 12; ++i) {
        double a = ref_f64_from_bits(p64[i]);
        for (int j = 0; j < 12; ++j) {
            double b = ref_f64_from_bits(p64[j]);
            for (int64_t op = 1; op <= 8; ++op)
                h = ref_mix(h, ref_norm64(ref_f64_to_bits(diff_f64_arith(op, a, b))));
            for (int64_t op = 0; op <= 10; ++op)
                h = ref_mix(h, (uint64_t)diff_f64_pred(op, a, b));
        }
        h = ref_mix(h, ref_norm64(ref_f64_to_bits(
            diff_f64_select(a, a, ref_f64_from_bits(p64[(i + 1) % 12])))));
        h = ref_mix(h, ref_norm32(ref_f32_to_bits(diff_f32_from_f64(a))));
        h = ref_mix(h, (uint64_t)diff_float_do_count(a));
        h = ref_mix(h, (uint64_t)diff_f64_truth(a));
        h = ref_mix(h, (uint64_t)diff_f64_bool_cast(a));
    }
    for (int64_t i = 0; i < 10; ++i)
        h = ref_mix(h, ref_norm32(ref_f32_to_bits(diff_f32_constant(i))));
    for (int64_t i = 0; i < 12; ++i)
        h = ref_mix(h, ref_norm64(ref_f64_to_bits(diff_f64_constant(i))));
    for (int i = 0; i < 8; ++i) {
        h = ref_mix(h, ref_norm32(ref_f32_to_bits(diff_f32_from_i64(si[i]))));
        h = ref_mix(h, ref_norm64(ref_f64_to_bits(diff_f64_from_i64(si[i]))));
    }
    for (int i = 0; i < 15; ++i) {
        h = ref_mix(h, ref_norm32(ref_f32_to_bits(diff_f32_from_u64(su[i]))));
        h = ref_mix(h, ref_norm64(ref_f64_to_bits(diff_f64_from_u64(su[i]))));
    }
    for (int i = 0; i < 11; ++i)
        h = ref_mix(h, (uint64_t)diff_f32_to_i64(ref_f32_from_bits(f32_i64_bits[i])));
    for (int i = 0; i < 10; ++i)
        h = ref_mix(h, (uint64_t)diff_f64_to_i64(ref_f64_from_bits(f64_i64_bits[i])));
    for (int i = 0; i < 8; ++i)
        h = ref_mix(h, diff_f32_to_u64(ref_f32_from_bits(f32_u64_bits[i])));
    for (int i = 0; i < 8; ++i)
        h = ref_mix(h, diff_f64_to_u64(ref_f64_from_bits(f64_u64_bits[i])));
    printf("%016llx\n", (unsigned long long)h);
    return 0;
}
#endif
