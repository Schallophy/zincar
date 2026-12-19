#ifndef TEST_HEADER_H
#define TEST_HEADER_H
#include <stdint.h>
#define HEADER_BIAS 7
struct HeaderPair { int32_t a; int32_t b; };
static int32_t header_sum(struct HeaderPair *p) {
    return p->a + p->b + HEADER_BIAS;
}
#endif
