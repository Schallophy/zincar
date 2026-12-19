#include <stdio.h>
#include <stdlib.h>
#include <stdint.h>
#include "xxhash.h"

int main(int argc, char **argv) {
    unsigned mode = (argc > 1) ? (unsigned)strtoul(argv[1], 0, 10) : 32u;
    unsigned len = (argc > 2) ? (unsigned)strtoul(argv[2], 0, 10) : 65536u;
    unsigned iters = (argc > 3) ? (unsigned)strtoul(argv[3], 0, 10) : 20000u;
    static uint8_t buf[65536];
    uint32_t st = 1;
    for (unsigned i = 0; i < sizeof(buf); i++) {
        st = st * 1664525u + 1013904223u;
        buf[i] = (uint8_t)(st >> 24);
    }
    if (len > sizeof(buf)) len = sizeof(buf);
    uint64_t acc = 0;
    if (mode == 32u) {
        for (unsigned i = 0; i < iters; i++) {
            acc ^= (uint64_t)XXH32(buf, len, (uint32_t)i);
        }
    } else {
        for (unsigned i = 0; i < iters; i++) {
            acc ^= XXH64(buf, len, (uint64_t)i);
        }
    }
    printf("%llu\n", (unsigned long long)(acc & 0x7fffffff));
    return 0;
}
