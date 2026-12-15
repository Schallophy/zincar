/* calls.c — the C counterpart to calls.zcr: the same call graph and arithmetic. */
#include <stdint.h>
#include <stdio.h>

static int64_t g1(int64_t x) { return x + 1; }
static int64_t g2(int64_t x) { return g1(x) * 3; }
static int64_t g3(int64_t x) { return g2(x) - 5; }

static int64_t mix4(int64_t a, int64_t b, int64_t c, int64_t d) {
    return (a * 5 + b * 3 + c - d) % 100003;
}

static int64_t compute(int64_t x) {
    return mix4(x, g3(x), g1(x), g2(x));
}

static int64_t even(int64_t n);
static int64_t odd(int64_t n) {
    if (n == 0) return 0;
    return even(n - 1);
}
static int64_t even(int64_t n) {
    if (n == 0) return 1;
    return odd(n - 1);
}

int main(void) {
    int64_t acc = 0;
    int64_t i = 0;
    while (i < 1000000) {
        acc = acc + compute(i) + (i % 3);
        acc = acc + even(i % 32);
        acc = acc ^ (acc >> 5);
        i = i + 1;
    }
    printf("calls=%lld\n", (long long)acc);
    return 0;
}
