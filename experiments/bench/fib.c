/* fib.c — the C counterpart to fib.zcr. */
#include <stdint.h>
#include <stdio.h>

static int64_t fib(int64_t n) {
    if (n < 2) return n;
    return fib(n - 1) + fib(n - 2);
}

int main(void) {
    printf("fib=%lld\n", (long long)fib(36));
    return 0;
}
