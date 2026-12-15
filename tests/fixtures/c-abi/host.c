#include <stdint.h>

extern int64_t alignment(void);
extern int64_t roundtrip(int64_t);
extern int64_t dispatch(int64_t);
extern int64_t reorder(int64_t, int64_t, int64_t, int64_t, int64_t, int64_t, int64_t, int64_t);

int64_t c_echo(int64_t x) { return x; }
int64_t rax(void) { return 89; }
int64_t dispatch_L1(void) { return 2; }

int64_t c_pack(int64_t a, int64_t b, int64_t c, int64_t d, int64_t e, int64_t f, int64_t g) {
    return a*1000000 + b*100000 + c*10000 + d*1000 + e*100 + f*10 + g;
}

int main(void) {
    if (roundtrip(INT64_MIN) != INT64_MIN || roundtrip(INT64_MAX) != INT64_MAX) return 1;
    if (dispatch(0) != 89 || dispatch(20) != 42 || dispatch(-3) != -4) return 2;
    if (reorder(-9, 2, 3, 4, 5, 6, 7, 8) != 8765432 - 9) return 3;
    if (alignment() != 18) return 4;
    return 0;
}
