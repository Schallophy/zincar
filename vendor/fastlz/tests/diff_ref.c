#include <stdint.h>
#include <stdio.h>
#include <string.h>

#include "fastlz.h"

#define GUARD 32
#define MAX_INPUT 131200
#define MAX_COMP 140000
#define MAX_DEC 131200

static uint8_t in_store[MAX_INPUT + 2 * GUARD];
static uint8_t comp_store[MAX_COMP + 2 * GUARD];
static uint8_t dec_store[MAX_DEC + 2 * GUARD];

static const int lengths[] = {
    16, 17, 31, 32, 33, 63, 64, 65, 97, 127, 128, 255, 256, 511, 512, 1000,
    4096, 8192, 16384, 32768, 65535, 65536, 65537, 131072
};

static void fill_input(uint8_t* p, int len, int pattern) {
    uint32_t st = 0x12345678u;
    for (int i = 0; i < len; i++) {
        st = st * 1664525u + 1013904223u;
        uint8_t rnd = (uint8_t)(st >> 24);
        uint8_t v = 0;
        if (pattern == 0) {
            v = 0;
        } else if (pattern == 1) {
            v = 0x5a;
        } else if (pattern == 2) {
            v = (uint8_t)(i & 255);
        } else if (pattern == 3) {
            v = rnd;
        } else if (pattern == 4) {
            v = (uint8_t)((i / 97) & 255);
        } else {
            if ((i & 63) < 48) {
                v = (uint8_t)((((i >> 6) * 29) + ((i & 7) * 11)) & 255);
            } else {
                v = rnd;
            }
        }
        p[i] = v;
    }
}

static uint32_t hash_bytes(const uint8_t* p, int n) {
    uint32_t h = 2166136261u;
    for (int i = 0; i < n; i++) {
        h = (h ^ p[i]) * 16777619u;
    }
    return h;
}

static void fill_bytes(uint8_t* p, int start, int n, uint8_t v) {
    for (int i = 0; i < n; i++) p[start + i] = v;
}

static int check_bytes(const uint8_t* p, int start, int n, uint8_t v) {
    for (int i = 0; i < n; i++) {
        if (p[start + i] != v) return 0;
    }
    return 1;
}

int main(void) {
    for (unsigned li = 0; li < sizeof(lengths) / sizeof(lengths[0]); li++) {
        int len = lengths[li];
        for (int pat = 0; pat < 6; pat++) {
            uint8_t* in = in_store + GUARD;
            uint8_t* comp = comp_store + GUARD;
            uint8_t* dec = dec_store + GUARD;
            fill_input(in, len, pat);
            fill_bytes(in_store, 0, GUARD, 0xA1);
            fill_bytes(in_store, GUARD + len, GUARD, 0xA2);
            uint32_t ihash = hash_bytes(in, len);
            for (int mode = 1; mode <= 3; mode++) {
                int comp_cap = len + len / 16 + 128;
                if (comp_cap > MAX_COMP || len > MAX_DEC) {
                    printf("FAIL capacity %d %d\n", len, pat);
                    return 1;
                }
                fill_bytes(comp_store, 0, GUARD, 0xC1);
                fill_bytes(comp_store, GUARD + comp_cap, GUARD, 0xC2);
                fill_bytes(comp, 0, comp_cap, 0xCC);
                int n;
                if (mode == 1) {
                    n = fastlz_compress_level(1, in, len, comp);
                } else if (mode == 2) {
                    n = fastlz_compress_level(2, in, len, comp);
                } else {
                    n = fastlz_compress(in, len, comp);
                }
                if (n <= 0 || n > comp_cap ||
                    !check_bytes(in_store, 0, GUARD, 0xA1) ||
                    !check_bytes(in_store, GUARD + len, GUARD, 0xA2) ||
                    !check_bytes(comp_store, 0, GUARD, 0xC1) ||
                    !check_bytes(comp_store, GUARD + comp_cap, GUARD, 0xC2) ||
                    !check_bytes(comp, n, comp_cap - n, 0xCC)) {
                    printf("FAIL compress %d %d %d n=%d\n", len, pat, mode, n);
                    return 1;
                }
                uint32_t chash = hash_bytes(comp, n);
                printf("C %d %d %d %d %u %u\n", len, pat, mode, n,
                       (unsigned)ihash, (unsigned)chash);

                fill_bytes(dec_store, 0, GUARD, 0xD1);
                fill_bytes(dec, 0, len, 0xCC);
                fill_bytes(dec_store, GUARD + len, GUARD, 0xD2);
                int m = fastlz_decompress(comp, n, dec, len);
                if (m != len || memcmp(dec, in, (size_t)len) != 0 ||
                    !check_bytes(dec_store, 0, GUARD, 0xD1) ||
                    !check_bytes(dec_store, GUARD + len, GUARD, 0xD2)) {
                    printf("FAIL decompress %d %d %d m=%d\n", len, pat, mode, m);
                    return 1;
                }
                printf("D %d %d %d %d %u\n", len, pat, mode, m,
                       (unsigned)hash_bytes(dec, m));

                int maxout = len - 1;
                fill_bytes(dec_store, 0, GUARD, 0xD1);
                fill_bytes(dec, 0, maxout, 0xCC);
                fill_bytes(dec_store, GUARD + maxout, GUARD, 0xE3);
                int r = fastlz_decompress(comp, n, dec, maxout);
                if (r != 0 ||
                    !check_bytes(dec_store, 0, GUARD, 0xD1) ||
                    !check_bytes(dec_store, GUARD + maxout, GUARD, 0xE3)) {
                    printf("FAIL maxout %d %d %d r=%d\n", len, pat, mode, r);
                    return 1;
                }
                printf("M %d %d %d %d %u\n", len, pat, mode, r,
                       (unsigned)hash_bytes(dec, maxout));
            }
        }
    }

    uint8_t* in = in_store + GUARD;
    uint8_t* comp = comp_store + GUARD;
    uint8_t* dec = dec_store + GUARD;
    fill_input(in, 64, 3);
    fill_bytes(comp_store, 0, GUARD, 0xC1);
    fill_bytes(comp_store, GUARD + 128, GUARD, 0xC2);
    fill_bytes(comp, 0, 128, 0xCC);
    int r0 = fastlz_compress_level(0, in, 64, comp);
    int r3 = fastlz_compress_level(3, in, 64, comp);
    if (r0 != 0 || r3 != 0 ||
        !check_bytes(comp_store, 0, GUARD, 0xC1) ||
        !check_bytes(comp_store, GUARD + 128, GUARD, 0xC2) ||
        !check_bytes(comp, 0, 128, 0xCC)) {
        printf("FAIL invalid level\n");
        return 1;
    }
    printf("E %d %d %u\n", r0, r3, (unsigned)hash_bytes(comp, 128));

    fill_bytes(dec_store, 0, GUARD, 0xD1);
    fill_bytes(dec, 0, 64, 0xCC);
    fill_bytes(dec_store, GUARD + 64, GUARD, 0xD2);
    comp[0] = 0x80;
    int bad = fastlz_decompress(comp, 1, dec, 64);
    if (bad != 0 ||
        !check_bytes(dec_store, 0, GUARD, 0xD1) ||
        !check_bytes(dec_store, GUARD + 64, GUARD, 0xD2) ||
        !check_bytes(dec, 0, 64, 0xCC)) {
        printf("FAIL invalid compressed level\n");
        return 1;
    }
    printf("F %d %u\n", bad, (unsigned)hash_bytes(dec, 64));
    return 0;
}
