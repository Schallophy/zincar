int main(void) {
    int sum = 0;
    for (int i = 0; i < 10; i++) {
        if (i == 3) continue;
        if (i == 8) break;
        sum += i;
    }
    if (sum != 0 + 1 + 2 + 4 + 5 + 6 + 7) return 1;
    int n = 0;
    do {
        n++;
        if (n == 2) continue;
    } while (n < 5);
    if (n != 5) return 2;
    int k = 0, w = 0;
    while (k < 7) {
        k++;
        if (k % 2 == 0) continue;
        w += k;
    }
    if (w != 1 + 3 + 5 + 7) return 3;
    int sw = 0;
    for (int i = 0; i < 5; i++) {
        switch (i) {
            case 0: sw += 10; break;
            case 2: sw += 20; break;
            case 4: sw += 30; break;
            default: sw += 1; break;
        }
    }
    if (sw != 10 + 1 + 20 + 1 + 30) return 4;
    int c = 0;
    for (int i = 0; i < 4; i++) {
        switch (i) {
            case 1: continue;
            default: c += i; break;
        }
    }
    if (c != 0 + 2 + 3) return 5;
    int x = 5;
    int r = (x > 3) ? (x * 2) : (x - 1);
    if (r != 10) return 6;
    int q = 0;
    if (0) q = 99; else if (1) q = 7; else q = 8;
    if (q != 7) return 7;
    return 0;
}
