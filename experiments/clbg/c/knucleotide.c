/*
 * k-nucleotide C reference for experiments/clbg.
 *
 * The Computer Language Benchmarks Game
 * https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/knucleotide.html
 *
 * Reads FASTA from stdin, extracts the sequence following >THREE, and counts
 * all 1/2-mers plus all k-mers for the five requested query lengths with a
 * fixed-capacity open-addressing hash table (splitmix64 hash, linear probing).
 */

#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

typedef struct {
    size_t cap;
    size_t len;
    size_t tomb;
    unsigned char *state;
    long long *keys;
    long long *vals;
} Map;

static uint64_t mix64(uint64_t z) {
    z += UINT64_C(0x9E3779B97F4A7C15);
    z = (z ^ (z >> 30)) * UINT64_C(0xBF58476D1CE4E5B9);
    z = (z ^ (z >> 27)) * UINT64_C(0x94D049BB133111EB);
    return z ^ (z >> 31);
}

static size_t capacity_for(size_t items) {
    if (items < 1) { items = 1; }
    size_t need = items + items / 2 + 1;
    if (need < 16) { need = 16; }
    size_t cap = 16;
    while (cap < need) { cap <<= 1; }
    return cap;
}

static int map_alloc(Map *m, size_t max_cap) {
    m->state = (unsigned char *)calloc(max_cap, 1);
    m->keys = (long long *)malloc(max_cap * sizeof(long long));
    m->vals = (long long *)malloc(max_cap * sizeof(long long));
    m->cap = max_cap;
    m->len = 0;
    m->tomb = 0;
    return m->state != 0 && m->keys != 0 && m->vals != 0;
}

static void map_free(Map *m) {
    free(m->state);
    free(m->keys);
    free(m->vals);
}

static void map_reset(Map *m, size_t cap) {
    m->cap = cap;
    m->len = 0;
    m->tomb = 0;
    memset(m->state, 0, cap);
}

static long long map_add(Map *m, long long key, long long delta) {
    const size_t cap = m->cap;
    const size_t mask = cap - 1;
    size_t slot = (size_t)(mix64((uint64_t)key) & mask);
    size_t first_tomb = SIZE_MAX;
    for (size_t i = 0; i < cap; i++) {
        unsigned char st = m->state[slot];
        if (st == 0) {
            size_t place = slot;
            if (first_tomb != SIZE_MAX) {
                place = first_tomb;
                m->tomb--;
            }
            m->state[place] = 1;
            m->keys[place] = key;
            m->vals[place] = delta;
            m->len++;
            return delta;
        }
        if (st == 1 && m->keys[slot] == key) {
            m->vals[slot] += delta;
            return m->vals[slot];
        }
        if (st == 2 && first_tomb == SIZE_MAX) { first_tomb = slot; }
        slot = (slot + 1) & mask;
    }
    if (first_tomb != SIZE_MAX) {
        m->state[first_tomb] = 1;
        m->keys[first_tomb] = key;
        m->vals[first_tomb] = delta;
        m->len++;
        m->tomb--;
        return delta;
    }
    return -1;
}

static long long map_get(const Map *m, long long key, long long dflt) {
    const size_t cap = m->cap;
    const size_t mask = cap - 1;
    size_t slot = (size_t)(mix64((uint64_t)key) & mask);
    for (size_t i = 0; i < cap; i++) {
        unsigned char st = m->state[slot];
        if (st == 0) { return dflt; }
        if (st == 1 && m->keys[slot] == key) { return m->vals[slot]; }
        slot = (slot + 1) & mask;
    }
    return dflt;
}

static int nt_code(int ch) {
    int c = ch & 7;
    if (c == 1) { return 0; }
    if (c == 3) { return 1; }
    if (c == 7) { return 2; }
    if (c == 4) { return 3; }
    return -1;
}

static char base_char(int code) {
    return "ACGT"[code & 3];
}

static void emit_freq(int klen, int key, long count, long total) {
    char code[3];
    if (klen == 1) {
        code[0] = base_char(key);
        code[1] = 0;
    } else {
        code[0] = base_char(key >> 2);
        code[1] = base_char(key);
        code[2] = 0;
    }
    printf("%s %.3f\n", code, 100.0f * (float)count / (float)total);
}

int main(void) {
    size_t icap = 16384;
    size_t ilen = 0;
    unsigned char *input = (unsigned char *)malloc(icap);
    if (input == 0) { return 3; }
    unsigned char buf[16384];
    size_t got;
    while ((got = fread(buf, 1, sizeof(buf), stdin)) > 0) {
        while (ilen + got > icap) {
            icap *= 2;
            unsigned char *grown = (unsigned char *)realloc(input, icap);
            if (grown == 0) { return 3; }
            input = grown;
        }
        memcpy(input + ilen, buf, got);
        ilen += got;
    }

    unsigned char *seq = (unsigned char *)malloc(ilen + 1);
    if (seq == 0) { return 3; }
    size_t slen = 0;
    int state = 0;
    int line_start = 1;
    int in_header = 0;
    int hdr_pos = 0;
    int hdr_ok = 0;
    const char *three = "THREE";
    for (size_t p = 0; p < ilen && state != 2; p++) {
        int ch = input[p];
        if (ch == '\n') {
            if (in_header) {
                if (hdr_ok && hdr_pos >= 5) { state = 1; }
                in_header = 0;
            }
            line_start = 1;
            continue;
        }
        if (line_start) {
            line_start = 0;
            if (ch == '>') {
                if (state == 1) { state = 2; break; }
                in_header = 1;
                hdr_ok = 1;
                hdr_pos = 0;
                continue;
            }
        }
        if (in_header) {
            if (hdr_pos < 5) {
                if (ch != (unsigned char)three[hdr_pos]) { hdr_ok = 0; }
                hdr_pos++;
            }
            continue;
        }
        if (state == 1) {
            int code = nt_code(ch);
            if (code >= 0) { seq[slen++] = (unsigned char)code; }
        }
    }
    free(input);

    Map map;
    if (!map_alloc(&map, capacity_for(slen))) { return 3; }

    long long c1[4] = {0, 0, 0, 0};
    long long c2[16] = {0};
    for (int k = 1; k <= 2; k++) {
        size_t expected = slen - (size_t)k + 1;
        if (k == 1 && expected > 4) { expected = 4; }
        if (k == 2 && expected > 16) { expected = 16; }
        map_reset(&map, capacity_for(expected));
        long long mask = (1LL << (2 * k)) - 1;
        long long key = 0;
        for (size_t i = 0; i < slen; i++) {
            key = ((key << 2) | seq[i]) & mask;
            if (i + 1 >= (size_t)k) {
                if (map_add(&map, key, 1) < 0) { return 3; }
            }
        }
        if (k == 1) {
            for (int i = 0; i < 4; i++) { c1[i] = map_get(&map, i, 0); }
        } else {
            for (int i = 0; i < 16; i++) { c2[i] = map_get(&map, i, 0); }
        }
    }

    int keys[16];
    long vals[16];
    for (int i = 0; i < 4; i++) { keys[i] = i; vals[i] = c1[i]; }
    for (int i = 1; i < 4; i++) {
        int k = keys[i]; long v = vals[i]; int j = i - 1;
        while (j >= 0 && (vals[j] < v || (vals[j] == v && keys[j] > k))) {
            keys[j + 1] = keys[j]; vals[j + 1] = vals[j]; j--;
        }
        keys[j + 1] = k; vals[j + 1] = v;
    }
    for (int i = 0; i < 4; i++) { emit_freq(1, keys[i], vals[i], (long)slen); }
    printf("\n");

    for (int i = 0; i < 16; i++) { keys[i] = i; vals[i] = c2[i]; }
    for (int i = 1; i < 16; i++) {
        int k = keys[i]; long v = vals[i]; int j = i - 1;
        while (j >= 0 && (vals[j] < v || (vals[j] == v && keys[j] > k))) {
            keys[j + 1] = keys[j]; vals[j + 1] = vals[j]; j--;
        }
        keys[j + 1] = k; vals[j + 1] = v;
    }
    for (int i = 0; i < 16; i++) {
        emit_freq(2, keys[i], vals[i], (long)(slen - 1));
    }
    printf("\n");

    const long long target_key[5] = {43, 172, 2767, 11337487, 46438350027LL};
    const int target_len[5] = {3, 4, 6, 12, 18};
    static const char *target_name[5] = {
        "GGT", "GGTA", "GGTATT", "GGTATTTTAATT", "GGTATTTTAATTTATAGT"
    };
    for (int t = 0; t < 5; t++) {
        int k = target_len[t];
        size_t expected = slen - (size_t)k + 1;
        if (expected < 1) { expected = 1; }
        if (k <= 6) {
            size_t possible = (size_t)1 << (2 * k);
            if (expected > possible) { expected = possible; }
        }
        map_reset(&map, capacity_for(expected));
        long long mask = (1LL << (2 * k)) - 1;
        long long key = 0;
        for (size_t i = 0; i < slen; i++) {
            key = ((key << 2) | seq[i]) & mask;
            if (i + 1 >= (size_t)k) {
                if (map_add(&map, key, 1) < 0) { return 3; }
            }
        }
        long long count = map_get(&map, target_key[t], 0);
        printf("%lld\t%s\n", count, target_name[t]);
    }

    map_free(&map);
    free(seq);
    return 0;
}
