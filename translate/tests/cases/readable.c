long long sum_even(long long n) {
    long long sum = 0;
    for (long long i = 1; i <= n; ++i) {
        if (i % 2 != 0) continue;
        sum += i;
    }
    return sum;
}

static int condition_and_step(void) {
    int n = 5;
    int steps = 0;
    for (; (n -= 1) > 0; ++steps) {
        if (n == 2) continue;
    }
    return n == 0 && steps == 4;
}

static int keep_assignment_value(void) {
    long long x = 1;
    long long used = (x += 2);
    unsigned char byte = 255;
    byte += 2;
    return x == 3 && used == 3 && byte == 1;
}

int main(void) {
    return !(sum_even(-3) == 0 && sum_even(2) == 2 &&
             sum_even(10) == 30 && condition_and_step() && keep_assignment_value());
}
