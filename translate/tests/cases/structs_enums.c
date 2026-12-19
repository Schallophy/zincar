#include <stdint.h>

typedef enum Color { RED = 1, GREEN = 5, BLUE } Color;

struct Pair { int32_t x; int32_t y; };
struct Mixed { uint8_t a; uint32_t b; void *p; };

static int32_t dist2(struct Pair *p) {
    return p->x * p->x + p->y * p->y;
}

int main(void) {
    if (RED != 1 || GREEN != 5 || BLUE != 6) return 1;
    struct Pair p = {3, 4};
    if (dist2(&p) != 25) return 2;
    p.x = 6;
    p.y = 8;
    if (dist2(&p) != 100) return 3;
    struct Pair *q = &p;
    q->x = 5;
    if (p.x != 5) return 4;
    if (sizeof(struct Pair) != 8) return 5;
    if (sizeof(struct Mixed) != 16) return 6;
    struct Mixed m;
    m.a = 7;
    m.b = 0xdeadbeefu;
    if (m.a != 7 || m.b != 0xdeadbeefu) return 7;
    uint32_t *tagged = (uint32_t *)&m.b;
    if (*tagged != 0xdeadbeefu) return 8;
    Color c = BLUE;
    if (c != 6) return 9;
    return 0;
}
