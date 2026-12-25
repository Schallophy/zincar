/*
 * regex-redux C reference for experiments/clbg.
 *
 * The Computer Language Benchmarks Game
 * https://benchmarksgame-team.pages.debian.net/benchmarksgame/performance/regexredux.html
 *
 * Uses explicit fixed-pattern matchers for the benchmark's nine DNA 8-mer
 * patterns and five magic replacement patterns, avoiding a PCRE2 dependency
 * while preserving the one-pattern-at-a-time semantics.
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int in_set(unsigned char c, const char *set) {
    for (; *set; set++) { if (c == (unsigned char)*set) { return 1; } }
    return 0;
}

static int match_at(const unsigned char *s, size_t p, int pi) {
    unsigned char a = s[p], b = s[p + 1], c = s[p + 2], d = s[p + 3];
    unsigned char e = s[p + 4], f = s[p + 5], g = s[p + 6], h = s[p + 7];
    switch (pi) {
    case 0:
        return (a=='a'&&b=='g'&&c=='g'&&d=='g'&&e=='t'&&f=='a'&&g=='a'&&h=='a') ||
               (a=='t'&&b=='t'&&c=='t'&&d=='a'&&e=='c'&&f=='c'&&g=='c'&&h=='t');
    case 1:
        return (in_set(a,"cgt")&&b=='g'&&c=='g'&&d=='g'&&e=='t'&&f=='a'&&g=='a'&&h=='a') ||
               (a=='t'&&b=='t'&&c=='t'&&d=='a'&&e=='c'&&f=='c'&&g=='c'&&in_set(h,"acg"));
    case 2:
        return (a=='a'&&in_set(b,"act")&&c=='g'&&d=='g'&&e=='t'&&f=='a'&&g=='a'&&h=='a') ||
               (a=='t'&&b=='t'&&c=='t'&&d=='a'&&e=='c'&&f=='c'&&in_set(g,"agt")&&h=='t');
    case 3:
        return (a=='a'&&b=='g'&&in_set(c,"act")&&d=='g'&&e=='t'&&f=='a'&&g=='a'&&h=='a') ||
               (a=='t'&&b=='t'&&c=='t'&&d=='a'&&e=='c'&&in_set(f,"agt")&&g=='c'&&h=='t');
    case 4:
        return (a=='a'&&b=='g'&&c=='g'&&in_set(d,"act")&&e=='t'&&f=='a'&&g=='a'&&h=='a') ||
               (a=='t'&&b=='t'&&c=='t'&&d=='a'&&in_set(e,"agt")&&f=='c'&&g=='c'&&h=='t');
    case 5:
        return (a=='a'&&b=='g'&&c=='g'&&d=='g'&&in_set(e,"acg")&&f=='a'&&g=='a'&&h=='a') ||
               (a=='t'&&b=='t'&&c=='t'&&in_set(d,"cgt")&&e=='c'&&f=='c'&&g=='c'&&h=='t');
    case 6:
        return (a=='a'&&b=='g'&&c=='g'&&d=='g'&&e=='t'&&in_set(f,"cgt")&&g=='a'&&h=='a') ||
               (a=='t'&&b=='t'&&in_set(c,"acg")&&d=='a'&&e=='c'&&f=='c'&&g=='c'&&h=='t');
    case 7:
        return (a=='a'&&b=='g'&&c=='g'&&d=='g'&&e=='t'&&f=='a'&&in_set(g,"cgt")&&h=='a') ||
               (a=='t'&&in_set(b,"acg")&&c=='t'&&d=='a'&&e=='c'&&f=='c'&&g=='c'&&h=='t');
    default:
        return (a=='a'&&b=='g'&&c=='g'&&d=='g'&&e=='t'&&f=='a'&&g=='a'&&in_set(h,"cgt")) ||
               (in_set(a,"acg")&&b=='t'&&c=='t'&&d=='a'&&e=='c'&&f=='c'&&g=='c'&&h=='t');
    }
}

static size_t replace_one(int pi, const unsigned char *src, size_t len,
                          unsigned char *dst) {
    size_t p = 0, o = 0;
    while (p < len) {
        int matched = 0;
        if (pi == 1 && p + 3 < len && src[p] == 't' && src[p+1] == 'H' &&
            src[p+2] == 'a' && (src[p+3] == 'N' || src[p+3] == 't')) {
            dst[o++] = '<'; dst[o++] = '4'; dst[o++] = '>';
            p += 4; matched = 1;
        } else if (pi == 2 && p + 2 < len &&
            ((src[p] == 'a' && src[p+1] == 'N' && src[p+2] == 'D') ||
             (src[p] == 'c' && src[p+1] == 'a' && src[p+2] == 'N') ||
             (src[p] == 'H' && src[p+1] == 'a' && (src[p+2] == 'D' || src[p+2] == 'S')) ||
             (src[p] == 'W' && src[p+1] == 'a' && src[p+2] == 'S'))) {
            dst[o++] = '<'; dst[o++] = '3'; dst[o++] = '>';
            p += 3; matched = 1;
        } else if (pi == 3 && p + 1 < len &&
            ((src[p] == 'a' && in_set(src[p+1], "NSt")) ||
             (src[p] == 'B' && src[p+1] == 'Y'))) {
            dst[o++] = '<'; dst[o++] = '2'; dst[o++] = '>';
            p += 2; matched = 1;
        } else if (pi == 4 && src[p] == '<') {
            size_t q = p + 1;
            while (q < len && src[q] != '>') { q++; }
            if (q < len && src[q] == '>') {
                dst[o++] = '|'; p = q + 1; matched = 1;
            }
        } else if (pi == 5 && src[p] == '|' && p + 1 < len && src[p+1] != '|') {
            size_t q = p + 2;
            while (q < len && src[q] != '|') { q++; }
            if (q < len && src[q] == '|') {
                dst[o++] = '-'; p = q + 1; matched = 1;
            }
        }
        if (!matched) { dst[o++] = src[p++]; }
    }
    return o;
}

int main(void) {
    size_t cap = 16384;
    size_t n = 0;
    unsigned char *input = (unsigned char *)malloc(cap);
    if (input == 0) { return 3; }
    unsigned char buf[16384];
    size_t got;
    while ((got = fread(buf, 1, sizeof(buf), stdin)) > 0) {
        while (n + got > cap) {
            cap *= 2;
            unsigned char *grown = (unsigned char *)realloc(input, cap);
            if (grown == 0) { return 3; }
            input = grown;
        }
        memcpy(input + n, buf, got);
        n += got;
    }
    size_t ilen = n;
    // Four passes can stay the same size and the <2>-replacement pass can
    // grow the sequence by up to 50%, so two input-sized buffers are enough.
    size_t seq_cap = ilen * 2 + 1024;
    unsigned char *seq = (unsigned char *)malloc(seq_cap);
    unsigned char *w1 = (unsigned char *)malloc(seq_cap);
    unsigned char *w2 = (unsigned char *)malloc(seq_cap);
    if (seq == 0 || w1 == 0 || w2 == 0) { return 3; }

    size_t slen = 0;
    size_t p = 0;
    while (p < ilen) {
        if (input[p] == '>') {
            while (p < ilen && input[p] != '\n') { p++; }
            if (p < ilen) { p++; }
        } else if (input[p] == '\n') {
            p++;
        } else {
            seq[slen++] = input[p++];
        }
    }

    static const char *patterns[9] = {
        "agggtaaa|tttaccct",
        "[cgt]gggtaaa|tttaccc[acg]",
        "a[act]ggtaaa|tttacc[agt]t",
        "ag[act]gtaaa|tttac[agt]ct",
        "agg[act]taaa|ttta[agt]cct",
        "aggg[acg]aaa|ttt[cgt]ccct",
        "agggt[cgt]aa|tt[acg]accct",
        "agggta[cgt]a|t[acg]taccct",
        "agggtaa[cgt]|[acg]ttaccct"
    };
    for (int pi = 0; pi < 9; pi++) {
        long count = 0;
        size_t q = 0;
        while (q + 8 <= slen) {
            if (match_at(seq, q, pi)) { count++; q += 8; } else { q++; }
        }
        printf("%s %ld\n", patterns[pi], count);
    }

    unsigned char *src = seq, *dst = w1;
    size_t len = slen;
    for (int pi = 1; pi <= 5; pi++) {
        len = replace_one(pi, src, len, dst);
        unsigned char *tmp = src; src = dst; dst = tmp;
    }
    printf("\n%zu\n%zu\n%zu\n", ilen, slen, len);
    free(input); free(seq); free(w1); free(w2);
    return 0;
}
