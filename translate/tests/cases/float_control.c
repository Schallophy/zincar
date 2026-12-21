/* Float/double conditions in C statements and logical operators. */
#include <stdint.h>

static int32_t side_calls = 0;
static double side_double(double v) {
    side_calls++;
    return v;
}
static float side_float(float v) {
    side_calls++;
    return v;
}

static int64_t logic_mix(float a, float b) {
    int64_t before = side_calls;
    int64_t n = 0;
    if (a && side_double(1.0)) n += 1;
    if (a || side_double(1.0)) n += 2;
    if (!a && side_float(b)) n += 4;
    if (!a || side_float(1.0f)) n += 8;
    if ((a && (b || side_double(1.0))) || side_double(1.0)) n += 16;
    if (!(a && b) && (a || b)) n += 32;
    return n * 64 + (side_calls - before);
}

static int32_t while_float(float x) {
    int32_t n = 0;
    while (x) {
        n++;
        if (n > 4) break;
        x = x - 1.0f;
    }
    return n;
}

static int32_t do_double(double x) {
    int32_t n = 0;
    do {
        n++;
        if (n > 4) break;
        x = x - x;
    } while (x);
    return n;
}

static int32_t for_float(float x) {
    int32_t n = 0;
    for (; x; x = x + 1.0f) {
        n++;
        if (n > 4) break;
    }
    return n;
}

static int32_t for_decl_double(double x) {
    int32_t n = 0;
    for (double step = 0.25; x; x = x - step) {
        n++;
        if (n > 4) break;
    }
    return n;
}

int main(void) {
    double inf = 1e400;
    double nan = inf - inf;
    float fnan = (float)nan;

    if (nan) {
        if (!nan) return 1;
    } else {
        return 2;
    }
    if (fnan) {
        if (!fnan) return 3;
    } else {
        return 4;
    }
    if (-0.0 || -0.0f) return 5;
    if (!(-0.0 == 0.0) || !(-0.0f == 0.0f)) return 6;

    /* Short-circuit float/double logical operands and side effects. */
    if (logic_mix(1.0f, 2.0f) != 1730) return 7;
    if (logic_mix(0.0f, 2.0f) != 3971) return 8;
    if (logic_mix(-0.0f, 0.0f) != 1667) return 9;
    if (logic_mix(nan, 0.0f) != 3779) return 10;
    if (logic_mix(0.0f, nan) != 3971) return 11;
    if (logic_mix(nan, nan) != 1730) return 12;

    /* C if/while/do/for conditions use truthiness (NaN is true). */
    if (while_float(2.0f) != 2) return 13;
    if (while_float(0.0f) != 0) return 14;
    if (while_float(-0.0f) != 0) return 15;
    if (while_float(nan) != 5) return 16;
    if (do_double(1.0) != 1) return 17;
    if (do_double(0.0) != 1) return 18;
    if (do_double(nan) != 5) return 19;
    if (for_float(-2.0f) != 2) return 20;
    if (for_float(-0.0f) != 0) return 21;
    if (for_float(nan) != 5) return 22;
    if (for_decl_double(1.0) != 4) return 23;
    if (for_decl_double(0.0) != 0) return 24;
    if (for_decl_double(nan) != 5) return 25;

    /* Conditional operator with float condition and float results. */
    if ((nan ? 1.0f : 2.0f) != 1.0f) return 26;
    if ((-0.0 ? 1.0 : 2.0) != 2.0) return 27;
    if ((0.0f ? 1.0f : 2.0f) != 2.0f) return 28;
    if ((1.0 ? 3.5f : 4.5f) != 3.5f) return 29;
    float mixed_f = 0.0f ? 2 : 3.5f;
    if (mixed_f != 3.5f) return 30;
    double mixed_d = 1.0 ? 2.0 : 3;
    if (mixed_d != 2.0) return 31;

    /* Discarded scalar float expression statements remain typed destinations. */
    float discarded = 1.0f;
    (discarded + 1.0f);
    if (discarded != 1.0f) return 32;

    return 0;
}
