/* branch.c — the C counterpart to branch.zcr: the same LCG, classifier, and state machine. */
#include <stdint.h>
#include <stdio.h>

static int64_t classify(int64_t x) {
    int64_t m = x % 251;
    if (m < 16) return 1;
    else if (m < 32) return 2;
    else if (m < 48) return 3;
    else if (m < 64) return 4;
    else if (m < 80) return 5;
    else if (m < 96) return 6;
    else if (m < 112) return 7;
    else if (m < 128) return 8;
    else if (m < 144) return 9;
    else if (m < 160) return 10;
    else if (m < 176) return 11;
    else if (m < 192) return 12;
    else if (m < 208) return 13;
    else if (m < 224) return 14;
    else if (m < 240) return 15;
    else return 16;
}

static int64_t step(int64_t st, int64_t x) {
    if (st == 0) {
        if (x % 3 == 0) return 1;
        return 2;
    } else if (st == 1) {
        if (x % 5 == 0) return 3;
        if (x % 7 == 0) return 4;
        return 0;
    } else if (st == 2) {
        if (x % 11 == 0) return 5;
        return 1;
    } else if (st == 3) {
        if ((x & 3) == 0) return 6;
        return 2;
    } else if (st == 4) {
        if (x % 13 == 0) return 7;
        return 0;
    } else if (st == 5) {
        if (x % 17 == 0) return 0;
        return 3;
    } else if (st == 6) {
        if (x % 19 == 0) return 4;
        return 5;
    } else {
        return 1;
    }
}

int main(void) {
    int64_t x = 12345;
    int64_t st = 0;
    int64_t acc = 0;
    int64_t i = 0;
    while (i < 5000000) {
        x = (x * 1103515245 + 12345) & 0x7fffffff;
        st = step(st, x);
        acc = acc + classify(x);
        i = i + 1;
    }
    printf("branch x=%lld st=%lld acc=%lld\n",
           (long long)x, (long long)st, (long long)acc);
    return 0;
}
