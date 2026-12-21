#include <stdint.h>

static uint32_t identity_one(uint32_t seed, uint32_t x) {
    return (x + 0u);
}

static uint32_t identity_many(uint32_t seed, uint32_t x) {
    uint32_t a = seed + 0u;
    uint32_t b = x - 0u;
    uint32_t c = x * 1u;
    uint32_t d = x | 0u;
    uint32_t e = x ^ 0u;
    uint32_t f = x & 0xffffffffu;
    uint32_t g = x << 0;
    uint32_t h = x >> 0;
    uint32_t i = x / 1u;
    return a + b + c + d + e + f + g + h + i;
}

static int32_t negative_literal(void) {
    return -7;
}

static uint64_t high_add(uint64_t x) {
    return x + 0xFFFFFFFFFFFFFFFFULL;
}

static uint64_t high_sub(uint64_t x) {
    return x - 0xFFFFFFFFFFFFFFFFULL;
}

static uint64_t high_mul(uint64_t x) {
    return x * 0x9E3779B185EBCA87ULL;
}

static uint64_t negate_min(void) {
    return -0x8000000000000000ULL;
}

static uint8_t chain_cast(uint8_t a, uint8_t b) {
    return (uint8_t)(a + b);
}

static uint8_t signed_to_unsigned_chain(int32_t v) {
    return (uint8_t)v;
}

static uint32_t conversions_must_stay(uint32_t u, int32_t s, uint64_t big) {
    uint8_t byte = (uint8_t)300;
    uint32_t wrap = u + 1u;
    uint32_t cmp = (s < (int32_t)u) ? 1u : 0u;
    uint64_t high = 0x8000000000000000ULL;
    uint32_t order = (big > high) ? 2u : 0u;
    uint32_t order2 = (big > 0x7FFFFFFFFFFFFFFFULL) ? 4u : 0u;
    int32_t div = s / 2;
    int32_t shift = s >> 1;
    uint32_t truth = (u + 3u) != 0u ? 8u : 0u;
    return byte + wrap + cmp + order + order2 + (uint32_t)(div + shift) + truth;
}

int main(void) {
    if (identity_one(7u, 0x80000000u) != 0x80000000u) return 1;
    if (identity_many(7u, 3u) != 31u) return 2;
    if (negative_literal() != -7) return 3;
    if (high_add(0u) != 0xFFFFFFFFFFFFFFFFULL) return 4;
    if (high_sub(0u) != 1u) return 5;
    if (high_mul(2u) != (2u * 0x9E3779B185EBCA87ULL)) return 6;
    if (chain_cast(200, 100) != 44) return 7;
    if (signed_to_unsigned_chain(-1) != 255) return 8;
    /* u=0xffffffff, s=-1, big=0x8000000000000000:
       byte=44, wrap=0, cmp=0 (signed -1 < unsigned? C promotes u to
       uint32_t so comparison is unsigned 0xffffffff, false), order=0,
       order2=4, div+shift=-1, truth=8 => 44 + 0 + 0 + 0 + 4 - 1 + 8 = 55 */
    if (conversions_must_stay(0xffffffffu, -1, 0x8000000000000000ULL) != 55u) return 9;
    if (conversions_must_stay(10u, 7, 0x8000000000000001ULL) !=
        (uint32_t)(44u + 11u + 1u + 2u + 4u + 3u + 3u + 8u)) return 10;
    int64_t smin = (int64_t)0x8000000000000000ULL;
    if (smin / 3 != -3074457345618258602LL || smin % 3 != -2) return 11;
    if (negate_min() != 0x8000000000000000ULL) return 12;
    return 0;
}
