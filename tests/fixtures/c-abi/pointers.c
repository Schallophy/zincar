#include <stddef.h>
#include <stdint.h>

extern uint32_t z_view(uint32_t *);
extern void z_maybe(uint32_t *);
extern uint32_t z_local(void);
extern uint32_t z_local_to_export(void);
extern int64_t z_mixed(uint8_t *, int8_t, int64_t, uint16_t, int64_t,
                       int64_t *, uint32_t *, uint32_t *);

static int saw_null;

void c_bump(uint32_t *p) {
    if (p) ++*p;
    else ++saw_null;
}

int64_t c_mixed(uint8_t *a, int8_t tag, int64_t c, uint16_t d, int64_t e,
                int64_t *f, uint32_t *g, uint32_t *h) {
    if (!a || tag != INT8_MIN || c != -17 || d != UINT16_MAX || e != 71 ||
        !f || !g || g != h || *a != 250 || *f != -45 || *g != 18) return 0;
    *a = 251;
    *f = 29;
    *h = 4900;
    return 42;
}

int main(void) {
    uint32_t p = 39;
    if (z_view(&p) != 42 || p != 42 || z_view(NULL) != 0 || saw_null) return 1;
    z_maybe(NULL);
    if (saw_null != 1 || z_local() != 41 || z_local_to_export() != 42) return 2;
    uint8_t a = 250;
    int64_t f = -45;
    uint32_t g = 18;
    if (z_mixed(&a, INT8_MIN, -17, UINT16_MAX, 71, &f, &g, &g) != 42 ||
        a != 251 || f != 29 || g != 4900) return 3;
    return 0;
}
