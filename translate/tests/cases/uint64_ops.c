#include <stdint.h>

int main(void) {
    uint64_t max = 0xFFFFFFFFFFFFFFFFull;
    uint64_t high = 0x8000000000000000ull;
    uint64_t sh = 5;

    /* Logical right shift (dynamic counts use the native ushr64 builtin). */
    if ((max >> 0) != max) return 1;
    if ((max >> 1) != 0x7FFFFFFFFFFFFFFFull) return 2;
    if ((max >> 31) != 0x1FFFFFFFFull) return 3;
    if ((max >> 63) != 1ull) return 4;
    if ((high >> 1) != 0x4000000000000000ull) return 5;
    if ((high >> 31) != 0x100000000ull) return 6;
    if ((max >> sh) != 0x07FFFFFFFFFFFFFFull) return 7;
    sh = 31;
    if ((high >> sh) != 0x100000000ull) return 8;

    /* Unsigned division/remainder: high-bit values, odd/even and large divisors. */
    if (max / 1ull != max || max % 1ull != 0ull) return 9;
    if (max / max != 1ull || max % max != 0ull) return 10;
    if (max / 2ull != 0x7FFFFFFFFFFFFFFFull || max % 2ull != 1ull) return 11;
    if (max / 3ull != 6148914691236517205ull || max % 3ull != 0ull) return 12;
    if (max / 7ull != 2635249153387078802ull || max % 7ull != 1ull) return 13;
    if (high / 3ull != 3074457345618258602ull || high % 3ull != 2ull) return 14;
    if (high / max != 0ull || high % max != high) return 15;
    if (max / 5ull != 3689348814741910323ull || max % 5ull != 0ull) return 16;

    /* Compound assignment takes the same native unsigned paths. */
    uint64_t q = max;
    q /= 3ull;
    if (q != 6148914691236517205ull) return 17;
    q = max;
    q %= 7ull;
    if (q != 1ull) return 18;
    q = max;
    q >>= sh;
    if (q != 0x1FFFFFFFFull) return 19;

    /* Signed division, remainder and arithmetic shift stay unchanged. */
    int64_t sa = -7;
    if (sa / 3 != -2 || sa % 3 != -1) return 20;
    if ((sa >> 1) != -4) return 21;
    int64_t smin = (int64_t)0x8000000000000000ull;
    if (smin / 3 != -3074457345618258602ll || smin % 3 != -2) return 22;
    if ((max / 3ull) == (uint64_t)(smin / 3)) return 23;
    return 0;
}
