static int shrink(int n) {
    int sum = 0;
    for (int i = 0; i < n; i += 1) {
        sum += i;
        n -= 2;
    }
    return sum;
}

static int grow_then_shrink(int n) {
    int sum = 0;
    for (int i = 0; i < n; i++) {
        if (i == 0) {
            n += 5;
            continue;
        }
        sum += i;
        n--;
    }
    return sum;
}

int main(void) {
    return shrink(10) != 6 || grow_then_shrink(1) != 6;
}
