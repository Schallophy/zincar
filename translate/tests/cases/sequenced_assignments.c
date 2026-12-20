#include <stdint.h>
static unsigned visits, hits;
static unsigned next(void) { ++visits; return 1; }
static unsigned hit(unsigned v) { ++hits; return v; }
int main(void) {
    uint8_t a[3] = {2, 250, 8};
    if (0 && (a[next()] += 10)) return 1;
    if (!(1 || (a[next()] += 10))) return 2;
    if (visits != 0 || a[1] != 250) return 3;
    unsigned y = (a[next()] += 10);
    if (y != 4 || visits != 1 || a[1] != 4 || a[0] != 2 || a[2] != 8) return 4;
    unsigned gate = 0;
    unsigned z = gate ? (a[next()] += hit(3)) : (a[next()] += hit(5));
    if (z != 9 || visits != 2 || hits != 1 || a[1] != 9) return 5;
    if (!(hit(1) && (a[next()] += 1) == 10)) return 6;
    if (visits != 3 || hits != 2) return 7;
    return 0;
}
