#include <stddef.h>
#include <stdint.h>

int64_t zincar_binary128_words(int64_t op, uint64_t a_hi, uint64_t a_lo,
                               uint64_t b_hi, uint64_t b_lo, uint64_t *out_hi,
                               uint64_t *out_lo);

static int same(int64_t op, uint64_t ah, uint64_t al, uint64_t bh, uint64_t bl,
                uint64_t expected_hi, uint64_t expected_lo) {
    uint64_t hi = 0, lo = 0;
    return zincar_binary128_words(op, ah, al, bh, bl, &hi, &lo)
        || hi != expected_hi || lo != expected_lo;
}

int main(void) {
    const uint64_t one = UINT64_C(0x3fff000000000000);
    const uint64_t two = UINT64_C(0x4000000000000000);
    const uint64_t three = UINT64_C(0x4000800000000000);
    const uint64_t four = UINT64_C(0x4001000000000000);
    const uint64_t half = UINT64_C(0x3ffe000000000000);
    const uint64_t negzero = UINT64_C(0x8000000000000000);
    const uint64_t qnan = UINT64_C(0x7fff800000000000);
    if (same(0, one, 1, two, 0, three, 0)) return 1;
    if (same(1, one, 1, one, 0, UINT64_C(0x3f8f000000000000), 0)) return 2;
    if (same(2, one, 1, one, 1, one, 2)) return 3;
    if (same(3, one, 0, two, 0, half, 0)) return 4;
    if (same(4, four, 0, 0, 0, two, 0)) return 5;
    if (same(4, negzero, 0, 0, 0, negzero, 0)) return 6;
    if (same(4, UINT64_C(0xbfff000000000000), 0, 0, 0, qnan, 0)) return 7;
    uint64_t hi = 100, lo = 200;
    if (zincar_binary128_words(5, one, 0, two, 0, &hi, &lo) != 1 || hi != 100 || lo != 200) return 8;
    if (zincar_binary128_words(0, one, 0, two, 0, NULL, &lo) != 1 || lo != 200) return 9;
    if (zincar_binary128_words(0, one, 0, two, 0, &hi, NULL) != 1 || hi != 100) return 10;
    return 0;
}
