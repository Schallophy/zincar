#include <stdint.h>

static const int32_t limit = 10;
static int32_t calls = 0;

static int32_t fact(int32_t n) {
    if (n <= 1) return 1;
    return n * fact(n - 1);
}

int32_t add3(int32_t a, int32_t b, int32_t c) {
    return a + b + c;
}

#define SQUARE(x) ((x) * (x))
#define MAX(a, b) ((a) > (b) ? (a) : (b))
#define FLAG 1

int main(void) {
    if (fact(5) != 120) return 1;
    if (add3(1, 2, 3) != 6) return 2;
    int32_t v = SQUARE(7);
    if (v != 49) return 3;
    int32_t i = 2;
    int32_t m = MAX(i++, 3);
    if (m != 3 || i != 3) return 4;
    if (limit != 10) return 5;
    calls++;
    calls += 2;
    if (calls != 3) return 6;
#if FLAG
    int ok = 1;
#else
    int ok = 0;
#endif
    if (!ok) return 7;
#ifdef UNDEFINED_MACRO
    return 8;
#endif
    int64_t big = (int64_t)1 << 40;
    if (big != 1099511627776ll) return 9;
    return 0;
}
