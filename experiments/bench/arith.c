/* arith.c — the C counterpart to arith.zcr: the same 30 million rounds, the same arithmetic and wraparound. */
#include <stdint.h>
#include <stdio.h>

int main(void) {
    int64_t s = 0;
    int64_t i = 0;
    while (i < 30000000) {
        s = s + (i * 7) / 3 - (s % 13);
        s = s ^ (s >> 4);
        i = i + 1;
    }
    printf("arith=%lld\n", (long long)s);
    return 0;
}
