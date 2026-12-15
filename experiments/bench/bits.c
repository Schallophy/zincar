/* bits.c — the C counterpart to bits.zcr: the same LFSR and popcount. */
#include <stdint.h>
#include <stdio.h>

enum { ROUNDS = 4000000 };

static int64_t lfsr(int64_t x) {
    int64_t bit = ((x >> 30) ^ (x >> 27)) & 1;
    return ((x << 1) | bit) & 0x7fffffff;
}

static int64_t pop16(int64_t x) {
    int64_t c = 0;
    int64_t v = x & 0xffff;
    while (v != 0) {
        c = c + (v & 1);
        v = v >> 1;
    }
    return c;
}

int main(void) {
    int64_t x = 1;
    int64_t acc = 0;
    int64_t pc = 0;
    int64_t i = 0;
    while (i < ROUNDS) {
        x = lfsr(x);
        pc = pc + pop16(x);
        acc = acc ^ (x << 3);
        acc = acc + (acc >> 7);
        i = i + 1;
    }
    printf("bits x=%lld acc=%lld pc=%lld\n",
           (long long)x, (long long)acc, (long long)pc);
    return 0;
}
