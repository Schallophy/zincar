#include <stdint.h>
#include <string.h>
extern _Float128 zincar_c_float128(int64_t, _Float128, _Float128);
typedef _Float128 (*quad_call)(int64_t, _Float128, _Float128);
static _Float128 from_words(uint64_t hi, uint64_t lo) {
    const uint64_t words[2] = {lo, hi};
    _Float128 value;
    memcpy(&value, words, sizeof value);
    return value;
}
static int check(_Float128 value, uint64_t hi, uint64_t lo) {
    uint64_t words[2];
    memcpy(words, &value, sizeof words);
    return words[1] == hi && words[0] == lo;
}
int main(void) {
    const uint64_t one=UINT64_C(0x3fff000000000000), two=UINT64_C(0x4000000000000000);
    const uint64_t four=UINT64_C(0x4001000000000000), half=UINT64_C(0x3ffe000000000000);
    const uint64_t negzero=UINT64_C(0x8000000000000000), nan=UINT64_C(0x7fff800000000000);
    const _Float128 a=from_words(one,0), adjacent=from_words(one,1), b=from_words(two,0);
    const quad_call call = zincar_c_float128;
    if (!check(call(1,adjacent,a),UINT64_C(0x3f8f000000000000),0)) return 1;
    if (!check(call(2,adjacent,adjacent),one,2)) return 2;
    if (!check(call(3,a,b),half,0)) return 3;
    if (!check(call(4,from_words(four,0),a),two,0)) return 4;
    if (!check(call(4,from_words(negzero,0),a),negzero,0)) return 5;
    if (!check(call(99,a,b),nan,0)) return 6;
    return 0;
}
