static int next(int *n) {
    ++*n;
    return *n;
}

int main(void) {
    int n = 4;
    int x = (int){next(&n)};
    unsigned char y = (unsigned char){257u};
    _Bool b = (_Bool){x + y};
    return !(n == 5 && x == 5 && y == 1 && b);
}
