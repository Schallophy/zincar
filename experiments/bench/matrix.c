/* matrix.c — the C counterpart to matrix.zcr: the same 256×256 triple loop. */
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>

enum { N = 256, MAT = N * N * 8, MOD = 1000003 };

static void fill(int64_t *a, int64_t seed) {
    int64_t i = 0;
    while (i < N) {
        int64_t j = 0;
        while (j < N) {
            a[i * N + j] = (i * 3 + j * 5 + seed) % 17 - 8;
            j = j + 1;
        }
        i = i + 1;
    }
}

static void mul(int64_t *a, int64_t *b, int64_t *c) {
    int64_t i = 0;
    while (i < N) {
        int64_t j = 0;
        while (j < N) {
            int64_t k = 0;
            int64_t s = 0;
            while (k < N) {
                s = s + a[i * N + k] * b[k * N + j];
                k = k + 1;
            }
            c[i * N + j] = s;
            j = j + 1;
        }
        i = i + 1;
    }
}

static int64_t checksum(int64_t *c) {
    int64_t s = 0;
    int64_t i = 0;
    while (i < N * N) {
        s = (s + c[i] * (i % 7 + 1)) % MOD;
        i = i + 1;
    }
    return s;
}

int main(void) {
    int64_t *a = (int64_t *)malloc(MAT);
    int64_t *b = (int64_t *)malloc(MAT);
    int64_t *c = (int64_t *)malloc(MAT);
    fill(a, 3);
    fill(b, -2);
    mul(a, b, c);
    int64_t sum = checksum(c);
    printf("matrix sum=%lld\n", (long long)sum);
    free(a);
    free(b);
    free(c);
    return 0;
}
