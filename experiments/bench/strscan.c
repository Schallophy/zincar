/* strscan.c — the C counterpart to strscan.zcr: the same fill pattern and the same scan. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

enum { CAP = 65536 };

typedef struct {
    int64_t lines;
    int64_t words;
    int64_t bytes;
} WC;

static void fill(uint8_t *buf, int64_t n) {
    int64_t i = 0;
    while (i < n) {
        int64_t v = (i * 37 + 11) % 101;
        int64_t b = 0;
        if (v < 10) {
            b = 32;
        } else if (v < 12) {
            b = 10;
        } else if (v < 14) {
            b = 9;
        } else {
            b = 97 + (v % 26);
        }
        buf[i] = (uint8_t)b;
        i = i + 1;
    }
}

static void scan(uint8_t *buf, int64_t n, WC *out) {
    out->lines = 0;
    out->words = 0;
    out->bytes = 0;
    int64_t i = 0;
    int64_t inword = 0;
    while (i < n) {
        int64_t c = buf[i];
        out->bytes = out->bytes + 1;
        if (c == 10) {
            out->lines = out->lines + 1;
        }
        if (c == 32 || c == 9 || c == 10 || c == 13) {
            inword = 0;
        } else {
            if (inword == 0) {
                out->words = out->words + 1;
                inword = 1;
            }
        }
        i = i + 1;
    }
}

int main(void) {
    uint8_t *buf = (uint8_t *)malloc(CAP);
    WC *one = (WC *)malloc(sizeof(WC));
    fill(buf, CAP);
    scan(buf, CAP, one);

    int64_t acc = 0;
    int64_t r = 0;
    while (r < 255) {
        scan(buf, CAP, one);
        acc = acc + one->bytes + one->words * 3 + one->lines * 7;
        r = r + 1;
    }

    printf("wc bytes=%lld lines=%lld words=%lld acc=%lld\n",
           (long long)one->bytes, (long long)one->lines,
           (long long)one->words, (long long)acc);
    free(buf);
    free(one);
    return 0;
}
