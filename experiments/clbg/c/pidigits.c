/*
 * pidigits C reference for experiments/clbg.
 *
 * The Computer Language Benchmarks Game
 * https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/pidigits.html
 *
 * Computes the first N decimal digits of pi with Machin's formula in fixed
 * point base 1e9, using only 64-bit integers (no GMP dependency).
 */

#include <stdio.h>
#include <stdlib.h>

#define BIG_BASE 1000000000LL
#define MAX_LIMBS 1300

static void big_zero(long long *a, int n) {
    for (int i = 0; i < n; i++) { a[i] = 0; }
}

static void big_copy(long long *dst, const long long *src, int n) {
    for (int i = 0; i < n; i++) { dst[i] = src[i]; }
}

static void big_div_small(long long *a, int top, long long d) {
    long long rem = 0;
    for (int i = top; i >= 0; i--) {
        long long cur = rem * BIG_BASE + a[i];
        a[i] = cur / d;
        rem = cur % d;
    }
}

static void big_mul_small(long long *a, int n, long long m) {
    long long carry = 0;
    for (int i = 0; i < n; i++) {
        long long cur = a[i] * m + carry;
        a[i] = cur % BIG_BASE;
        carry = cur / BIG_BASE;
    }
}

static void big_add(long long *a, const long long *b, int n) {
    long long carry = 0;
    for (int i = 0; i < n; i++) {
        long long cur = a[i] + b[i] + carry;
        if (cur >= BIG_BASE) { cur -= BIG_BASE; carry = 1; } else { carry = 0; }
        a[i] = cur;
    }
}

static void big_sub(long long *a, const long long *b, int n) {
    long long borrow = 0;
    for (int i = 0; i < n; i++) {
        long long cur = a[i] - b[i] - borrow;
        if (cur < 0) { cur += BIG_BASE; borrow = 1; } else { borrow = 0; }
        a[i] = cur;
    }
}

static void atan_inv(long long x, int limbs, long long *out,
                     long long *p, long long *term) {
    big_zero(out, limbs);
    big_zero(p, limbs);
    p[limbs - 1] = 1;
    int top = limbs - 1;
    big_div_small(p, top, x);
    while (top >= 0 && p[top] == 0) { top--; }
    long long x2 = x * x;
    long long k = 0;
    while (top >= 0) {
        big_zero(term, limbs);
        big_copy(term, p, top + 1);
        big_div_small(term, top, 2 * k + 1);
        if ((k & 1) == 0) { big_add(out, term, limbs); }
        else { big_sub(out, term, limbs); }
        big_div_small(p, top, x2);
        while (top >= 0 && p[top] == 0) { top--; }
        k++;
    }
}

int main(int argc, char **argv) {
    long parsed = argc > 1 ? strtol(argv[1], 0, 10) : 10000L;
    if (parsed <= 0 || parsed > 10000L) {
        fputs("pidigits: N must be in 1..10000\n", stderr);
        return 2;
    }
    int n = (int)parsed;
    int digits = ((n + 45 + 8) / 9) * 9;
    int limbs = digits / 9 + 1;
    if (limbs > MAX_LIMBS) { return 2; }
    long long a5[MAX_LIMBS], b5[MAX_LIMBS], t5[MAX_LIMBS];
    long long a239[MAX_LIMBS], b239[MAX_LIMBS], t239[MAX_LIMBS];
    big_zero(a5, limbs);
    big_zero(b5, limbs);
    big_zero(t5, limbs);
    big_zero(a239, limbs);
    big_zero(b239, limbs);
    big_zero(t239, limbs);
    atan_inv(5, limbs, a5, b5, t5);
    atan_inv(239, limbs, a239, b239, t239);
    big_mul_small(a5, limbs, 16);
    big_mul_small(a239, limbs, 4);
    big_sub(a5, a239, limbs);

    int emitted = 0;
    int limb = limbs - 2;
    int pos = 8;
    long long pow10 = 100000000LL;
    while (emitted < n) {
        int digit = (int)((a5[limb] / pow10) % 10);
        putchar('0' + digit);
        emitted++;
        if (emitted % 10 == 0) { printf("\t:%d\n", emitted); }
        if (--pos < 0) { pos = 8; limb--; pow10 = 100000000LL; }
        else { pow10 /= 10; }
    }
    return 0;
}
