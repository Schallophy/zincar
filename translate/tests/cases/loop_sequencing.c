#include <stdint.h>
static int32_t g;
static int32_t f(int32_t x) { g = 10 * g + x; return x; }
int main(void) {
    int32_t i = 0;
    int32_t j = 0;
    g = 0;
    for (; (f(1), i) < 3; (f(3), ++i)) {
        if (i == 1) continue;
        g = 10 * g + 2;
        ++j;
    }
    /* Test: 1; selected body: 2; update (even on continue): 3. */
    if (j != 2 || i != 3 || g != 123131231) return 1;
    return 0;
}
