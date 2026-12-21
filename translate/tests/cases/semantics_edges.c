/* Semantic edge cases for the C -> Zincar translator: switch on unsigned
   subjects with high-bit case values, void conditional evaluation, address-of
   statements with side effects, and memcpy used in a value context. */
#include <stdint.h>
#include <string.h>

static uint32_t g = 0;
static void bump(uint32_t x) { g = g * 31u + x; }
static void bump2(uint32_t x) { g = g * 17u + x; }

static uint32_t sw32(uint32_t x) {
    switch (x) {
    case 0xFFFFFFFFu: return 11;
    case 0x80000000u: return 22;
    case 0u: return 33;
    default: return 44;
    }
}

static uint32_t sw64(uint64_t x) {
    switch (x) {
    case 0xFFFFFFFFFFFFFFFFull: return 5;
    case 0x8000000000000000ull: return 6;
    case 0ull: return 7;
    default: return 8;
    }
}

static uint32_t sw_s(int64_t x) {
    switch (x) {
    case -1: return 1;
    case -2147483648ll: return 2;
    case 0: return 3;
    default: return 4;
    }
}

static uint32_t collide(uint32_t x) {
    uint32_t zarg_x = x + 1u;
    return zarg_x;
}

enum Pick { EA = 0, EB = 5, EC = 9 };

static uint32_t enum_pick(enum Pick e) {
    switch (e) {
    case EA: return 1u;
    case EB: return 2u;
    case EC: return 3u;
    default: return 0u;
    }
}

int main(void) {
    uint8_t src[8] = {1, 2, 3, 4, 5, 6, 7, 8};
    uint32_t x = 0;
    uint32_t m = 0;
    uint32_t arr[4] = {10, 20, 30, 40};

    /* memcpy in a value context needs the local address and returns dst. */
    void *rp = memcpy(&x, src, 4);
    if (rp != &x) return 1;
    if (x != 0x04030201u) return 2;
    if (memcpy(&m, src + 2, 4) != &m) return 3;
    if (m != 0x06050403u) return 4;

    /* Void conditional expressions must evaluate the selected arm. */
    (0 ? bump(1) : bump2(2));
    (1 ? bump(3) : bump2(4));
    if (g != 65u) return 5;
    uint32_t sel = 1;
    (sel ? bump2(5) : bump(6));
    if (g != 65u * 17u + 5u) return 6;

    /* Address-of statement still evaluates side effects in its operand. */
    uint32_t i = 0;
    &arr[i++];
    if (i != 1u) return 7;

    if (sw32(0xFFFFFFFFu) != 11 || sw32(0x80000000u) != 22 ||
        sw32(0) != 33 || sw32(9) != 44) return 8;
    if (sw64(0xFFFFFFFFFFFFFFFFull) != 5 ||
        sw64(0x8000000000000000ull) != 6 ||
        sw64(0) != 7 || sw64(1) != 8) return 9;
    if (sw_s(-1) != 1 || sw_s(-2147483648ll) != 2 ||
        sw_s(0) != 3 || sw_s(7) != 4) return 10;

    /* Unsigned 64-bit division/remainder edge values (native udiv64/urem64). */
    uint64_t big = 0xFFFFFFFFFFFFFFFFull;
    if (big / 1ull != big) return 11;
    if (big / big != 1ull || big % big != 0ull) return 12;
    if (big / 2ull != 0x7FFFFFFFFFFFFFFFull || big % 2ull != 1ull) return 13;
    if (0x8000000000000000ull / 3ull != 3074457345618258602ull) return 14;
    if (0x8000000000000000ull % 3ull != 2ull) return 15;
    if (0xFEDCBA9876543210ull / 0x123456789ABCDEFull != 224ull) return 16;
    if (0xFEDCBA9876543210ull % 0x123456789ABCDEFull != 240ull) return 17;

    /* Signed division truncates toward zero and remainder follows dividend. */
    int64_t sa = -7, sb = 3;
    if (sa / sb != -2 || sa % sb != -1) return 18;
    sa = 7; sb = -3;
    if (sa / sb != -2 || sa % sb != 1) return 19;

    /* Function whose local shares the generated parameter-alias prefix. */
    if (collide(41u) != 42u) return 20;
    if (enum_pick(EA) != 1u || enum_pick(EB) != 2u || enum_pick(EC) != 3u) return 21;
    return 0;
}
