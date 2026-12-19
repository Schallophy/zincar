#include <stdint.h>

static int sum4(int *p) {
    int s = 0;
    for (int i = 0; i < 4; i++) s += p[i];
    return s;
}

static void bump(int *p, int n) {
    for (int i = 0; i < n; i++) p[i] += 10;
}

int main(void) {
    int a[4] = {1, 2, 3, 4};
    int *p = a;
    int *q = a + 3;
    if (q - p != 3) return 1;
    if (p < q != 1) return 2;
    if (p[1] != 2) return 3;
    if (*(p + 2) != 3) return 4;
    if (sum4(a) != 10) return 5;
    bump(a, 4);
    if (a[0] != 11 || a[3] != 14) return 6;
    int x = 42;
    int *px = &x;
    *px = *px + 1;
    if (x != 43) return 7;
    uint8_t bytes[8];
    for (int i = 0; i < 8; i++) bytes[i] = (uint8_t)(i * 3);
    uint8_t *bp = bytes + 2;
    if (bp[0] != 6 || bp[5] != 21) return 8;
    if ((int)(bp - bytes) != 2) return 9;
    int *np = 0;
    if (np != 0) return 10;
    int z[3] = {0};
    if (z[0] != 0 || z[2] != 0) return 11;
    return 0;
}
