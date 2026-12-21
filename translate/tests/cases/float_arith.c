/* Scalar C float/double arithmetic, literals, operators and functions.
   The reference build uses clang-18 -std=c99 -O2 -ffp-contract=off; the
   translated program must agree on these IEEE binary32/binary64 checks. */
#include <stdint.h>

static double add64(double a, double b) { return a + b; }
static float add32(float a, float b) { return a + b; }
static double mix_params(float a, double b, int32_t c, uint64_t d) {
    double r = (double)a + b * 2.0;
    r -= (double)c;
    r *= 1.5;
    r /= (double)(d & 7u);
    return r;
}

static float modified_param(float x, int32_t n) {
    while (n > 0) {
        x = x + 0.5f;
        n--;
    }
    return x;
}

static float step_incdec(float x) {
    float a = x++;
    float b = ++x;
    float c = x--;
    float d = --x;
    return a + b + c + d + x;
}

static double conditional_math(double x, double y, int32_t pick) {
    double a = (x > y) ? (x * y) : (x + y);
    double b = pick ? a : -a;
    return b;
}

static float autocast_mix(float x, double y) {
    return x + (float)y;
}

int main(void) {
    /* Decimal and hex literals round to exact binary32/binary64 patterns. */
    if (0.1f != 0x1.99999ap-4f) return 1;
    if (0.1 != 0x1.999999999999ap-4) return 2;
    if (0x1.fffffep+127f != 0x1.fffffep+127f) return 3;
    if (0x1p-149f <= 0.0f || 0x1p-149f + 0x1p-149f != 0x1p-148f) return 4;
    if (0x1p-1074 <= 0.0 || 0x1p-1074 + 0x1p-1074 != 0x1p-1073) return 5;
    if (sizeof(float) != 4 || sizeof(double) != 8) return 6;
    if ((float)0x1.fffffep+127f * 2.0f != 1e400f) return 7;
    if ((float)0x1p-149f * 0.5f != 0.0f) return 8;

    /* Basic arithmetic, unary minus and mixed f32/f64 promotions. */
    if (add32(1.5f, 0.25f) != 1.75f) return 9;
    if (add64(1.5, 0.25) != 1.75) return 10;
    if (1.5f - 0.25f != 1.25f || 1.5f * 0.5f != 0.75f || 7.5f / 2.5f != 3.0f) return 11;
    if (-(-0.0) != 0.0 || -0.0 != 0.0) return 12;
    if (-0.0f != 0.0f || !(-0.0f == 0.0f)) return 13;
    if (autocast_mix(1.5f, 2.25) != 3.75f) return 14;

    /* Ties-to-even at binary32 and binary64 mantissa boundaries. */
    if (1.0f + 0x1p-24f != 1.0f) return 15;
    if (0x1.000002p0f + 0x1p-24f != 0x1.000004p0f) return 16;
    if (1.0 + 0x1p-53 != 1.0) return 17;
    if (0x1.0000000000001p0 + 0x1p-53 != 0x1.0000000000002p0) return 18;

    /* No fused multiply-add contraction: these round at each operation. */
    if (0x1.000002p0f * 0x1.fffffep-1f - 1.0f != 0.0f) return 19;
    if (0x1.0000000000001p0 * 0x1.fffffffffffffp-1 - 1.0 != 0.0) return 20;

    /* Compound assignment and ++/--. */
    float cf = 1.0f;
    cf += 0.5f;
    if (cf != 1.5f) return 21;
    cf -= 0.25f;
    if (cf != 1.25f) return 22;
    cf *= 2.0f;
    if (cf != 2.5f) return 23;
    cf /= 0.5f;
    if (cf != 5.0f) return 24;
    double cd = 3.0;
    cd += 1.0f;
    cd *= 2.5f;
    cd -= 0.5;
    cd /= 2.0;
    if (cd != 4.75) return 25;
    if (step_incdec(1.0f) != (1.0f + 3.0f + 3.0f + 1.0f + 1.0f)) return 26;

    /* Function parameters, modified parameter copies and returns. */
    if (modified_param(1.0f, 4) != 3.0f) return 27;
    if (mix_params(1.5f, 2.0, -3, 4u) != 3.1875) return 28;
    if (conditional_math(2.0, 3.0, 1) != 5.0) return 29;
    if (conditional_math(2.0, 3.0, 0) != -5.0) return 30;
    if (conditional_math(5.0, 3.0, 1) != 15.0) return 31;

    /* Comparisons and NaN classes from IEEE overflow. */
    double inf = 1e400;
    double ninf = -inf;
    double nan = inf - inf;
    if (!(inf > 0x1.fffffffffffffp+1023) || !(ninf < -1.0)) return 32;
    if (inf + 1.0 != inf || ninf * 2.0 != ninf) return 33;
    if (!(nan != nan) || nan == nan || nan < 0.0 || nan <= 0.0 || nan > 0.0 || nan >= 0.0) return 34;
    if (!(0.0 < nan) && !(nan != 0.0)) return 35;
    if (1.0f / inf != 0.0 || -1.0f / inf != 0.0) return 36;
    float finf = 1e400f;
    float fnan = finf - finf;
    if (!(fnan != fnan) || fnan == fnan || fnan < 1.0f || fnan >= 1.0f) return 37;
    if (!(finf > 0x1.fffffep+127f) || !(finf + 1.0f == finf)) return 38;

    /* Saturation-free widening/narrowing conversions. */
    double wide = (double)0x1.000002p0f;
    if (wide != 0x1.000002p0) return 39;
    float narrow = (float)0x1.0000010000001p0;
    if (narrow != 0x1.000002p0f) return 40;
    if ((float)0x1p-1074 != 0.0f) return 41;
    if ((float)0x1p-1075 != 0.0f) return 42;
    float mixed_cf = 1.5f;
    mixed_cf *= 2.25;
    if (mixed_cf != 3.375f) return 43;
    mixed_cf += 0.125;
    if (mixed_cf != 3.5f) return 44;

    return 0;
}
