#include <stdint.h>

static uint32_t do_fast(uint32_t n) {
    uint32_t i = 0, sum = 0;
    do {
        sum = sum * 3 + i;
        i++;
    } while (i < n);
    return sum;
}

static uint32_t do_continue(uint32_t n) {
    uint32_t i = 0, sum = 0;
    do {
        i++;
        if ((i & 1u) != 0u) continue;
        sum += i * 7u;
    } while (i < n);
    return sum;
}

int main(void) {
    uint32_t a = do_fast(7);
    uint32_t b = do_continue(12);
    if (a != 543u) return 1;
    if (b != 294u) return 2;    /* 2+4+6+8+10+12 = 42 * 7 = 294 */
    return 0;
}
