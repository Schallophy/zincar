#include <stdint.h>
#include "test_header.h"

// keep this function comment across translation
static int32_t use_header(int32_t x) {
    struct HeaderPair p = {x, 5};
    return header_sum(&p);
}

int main(void) {
    if (use_header(10) != 22) return 1;
#if HEADER_BIAS == 7
    return 0;
#else
    return 2;
#endif
}
