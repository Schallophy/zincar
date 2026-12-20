#include <stdint.h>
#include <string.h>
#ifndef __FLT128_MANT_DIG__
#error "This adapter needs a C compiler with IEEE binary128 _Float128"
#endif
#if __FLT128_MANT_DIG__ != 113 || __BYTE_ORDER__ != __ORDER_LITTLE_ENDIAN__
#error "This adapter is validated only for little-endian IEEE binary128"
#endif
_Static_assert(sizeof(_Float128) == 2 * sizeof(uint64_t), "unexpected float representation");

extern int64_t zincar_binary128_words(int64_t, uint64_t, uint64_t, uint64_t,
                                     uint64_t, uint64_t *, uint64_t *);

// This symbol uses the compiler's actual _Float128 calling convention.
// memcpy transfers representations only; no host floating arithmetic occurs.
_Float128 zincar_c_float128(int64_t op, _Float128 a, _Float128 b) {
    uint64_t left[2], right[2], out[2] = {0, 0};
    memcpy(left, &a, sizeof left);
    memcpy(right, &b, sizeof right);
    if (zincar_binary128_words(op, left[1], left[0], right[1], right[0], &out[1], &out[0])) {
        out[0] = 0;
        out[1] = UINT64_C(0x7fff800000000000);
    }
    _Float128 result;
    memcpy(&result, out, sizeof result);
    return result;
}
