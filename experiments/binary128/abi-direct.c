#include <stdint.h>
#include <string.h>

#if !defined(__FLT128_MANT_DIG__) || __FLT128_MANT_DIG__ != 113 || __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "The independent host must support little-endian IEEE binary128"
#endif
_Static_assert(sizeof(_Float128) == 16, "C binary128 must have 16 bytes");

_Float128 zincar_keep(_Float128);
uint64_t zincar_read(_Float128);
_Float128 zincar_make(uint64_t, uint64_t);
_Float128 zincar_to_c(_Float128, _Float128);
_Float128 zincar_from_c(_Float128, int64_t, _Float128, uint64_t, _Float128,
                       int64_t, _Float128, uint64_t, _Float128, int64_t,
                       _Float128, uint64_t, _Float128, int64_t, _Float128,
                       _Float128, _Float128);

static _Float128 bits(uint64_t hi, uint64_t lo) {
    const uint64_t words[2] = {lo, hi};
    _Float128 x;
    memcpy(&x, words, 16);
    return x;
}
static int matches(_Float128 value, uint64_t hi, uint64_t lo) {
    uint64_t words[2];
    memcpy(words, &value, 16);
    return words[0] == lo && words[1] == hi;
}
static const uint64_t ONE = UINT64_C(0x3fff000000000000);

_Float128 host_quad(_Float128 a, int64_t p0, _Float128 b, uint64_t p1,
                    _Float128 c, int64_t p2, _Float128 d, uint64_t p3,
                    _Float128 e, int64_t p4, _Float128 f, uint64_t p5,
                    _Float128 g, int64_t p6, _Float128 h, _Float128 i, _Float128 j) {
    if (p0 != -1 || p1 != 2 || p2 != -3 || p3 != 4 || p4 != -5 || p5 != 6 || p6 != -7)
        return bits(0, 0);
    if (!matches(a, ONE, 1) || !matches(b, ONE, 2) || !matches(c, ONE, 3) ||
        !matches(d, ONE, 4) || !matches(e, ONE, 5) || !matches(f, ONE, 6) ||
        !matches(g, ONE, 7) || !matches(h, ONE, 8) || !matches(i, ONE, 9))
        return bits(0, 0);
    return j;
}

int main(void) {
    const uint64_t nansign = UINT64_C(0xffff800000000000), negzero = UINT64_C(0x8000000000000000);
    const uint64_t payload = UINT64_C(0xdeadbeeff00dcafe);
    if (!matches(zincar_keep(bits(nansign, payload)), nansign, payload)) return 1;
    if (!matches(zincar_keep(bits(negzero, 0)), negzero, 0)) return 2;
    if (zincar_read(bits(negzero, payload)) != payload) return 3;
    if (!matches(zincar_make(0, 1), 0, 1)) return 4;
    if (!matches(zincar_to_c(bits(ONE, 1), bits(nansign, payload)), nansign, payload)) return 5;
    if (!matches(zincar_from_c(bits(ONE,1),-1,bits(ONE,2),2,bits(ONE,3),-3,bits(ONE,4),4,
                               bits(ONE,5),-5,bits(ONE,6),6,bits(ONE,7),-7,bits(ONE,8),bits(ONE,9),
                               bits(nansign,payload)),nansign,payload)) return 6;
    return 0;
}
