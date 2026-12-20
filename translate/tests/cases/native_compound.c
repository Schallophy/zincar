static long long next(long long *count) {
    *count += 1;
    return 4;
}

static long long note(long long *trace, int digit) {
    *trace = *trace * 10 + digit;
    return digit;
}

int main(void) {
    long long x = 17;
    int positive = 4;
    x += positive;
    x -= (long long)positive + 1LL;
    x *= -3;
    x /= 5;
    if (x != -9) return 1;

    long long count = 0;
    x += next(&count);
    if (count != 1 || x != -5) return 2;

    long long result = (x += 7);
    if (result != 2 || x != 2) return 3;

    unsigned long long wrapping = ~0ULL;
    wrapping += 2;
    unsigned char narrow = 255;
    narrow += 3;
    long long indexed[3] = { 4, 5, 6 };
    int index = 0;
    indexed[index++] += 6;
    if (wrapping != 1 || narrow != 2 || index != 1 || indexed[0] != 10) return 4;
    long long trace = 0;
    x += (note(&trace, 1), note(&trace, 2));
    if (trace != 12 || x != 4) return 5;
    return 0;
}
