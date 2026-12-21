#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

#include "fastlz.h"

#define MAX_INPUT 131072
#define MAX_COMP 140000

static uint8_t input[MAX_INPUT];
static uint8_t comp[MAX_COMP];
static uint8_t out[MAX_INPUT];

static void fill_input(unsigned len) {
    uint32_t st = 1u;
    for (unsigned i = 0; i < len; i++) {
        st = st * 1664525u + 1013904223u;
        uint8_t rnd = (uint8_t)(st >> 24);
        uint8_t v;
        if ((i & 7u) == 0u) {
            v = rnd;
        } else {
            v = (uint8_t)((i / 5u + (i & 31u) * 3u) & 255u);
        }
        input[i] = v;
    }
}

int main(int argc, char** argv) {
    unsigned mode = (argc > 1) ? (unsigned)strtoul(argv[1], 0, 10) : 1u;
    unsigned len = (argc > 2) ? (unsigned)strtoul(argv[2], 0, 10) : 65536u;
    unsigned iters = (argc > 3) ? (unsigned)strtoul(argv[3], 0, 10) : 1000u;
    if (len < 16u || len > MAX_INPUT || mode < 1u || mode > 4u) return 3;
    fill_input(len);
    uint32_t acc = 2166136261u;
    int n = 0;
    if (mode <= 2u) {
        for (unsigned i = 0; i < iters; i++) {
            n = fastlz_compress_level((int)mode, input, (int)len, comp);
            if (n <= 0 || n > MAX_COMP) return 2;
            acc = (acc ^ (uint32_t)n ^ (uint32_t)comp[0] ^
                   ((uint32_t)comp[n - 1] << 8) ^ (uint32_t)i) * 16777619u;
        }
    } else {
        int level = (mode == 3u) ? 1 : 2;
        n = fastlz_compress_level(level, input, (int)len, comp);
        if (n <= 0 || n > MAX_COMP) return 2;
        for (unsigned i = 0; i < iters; i++) {
            int m = fastlz_decompress(comp, n, out, (int)len);
            if (m != (int)len) return 2;
            acc = (acc ^ (uint32_t)m ^ (uint32_t)out[0] ^
                   ((uint32_t)out[m - 1] << 8) ^ (uint32_t)i) * 16777619u;
        }
    }
    printf("%u %d\n", (unsigned)acc, n);
    return 0;
}
