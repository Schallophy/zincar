#include <stdint.h>

typedef struct { int id; } Win;
static Win app_window = { 1 };

void *c_app_open(int32_t x) { return x == 1 ? &app_window : 0; }

uint64_t c_app_strlen(const char *s) {
    if (!s) return UINT64_MAX;
    uint64_t n = 0;
    while (s[n]) n++;
    return n;
}

uint64_t c_app_hash(const uint8_t *p, int64_t n) {
    uint64_t h = UINT64_C(1469598103934665603);
    if (!p) return 0;
    for (int64_t i = 0; i < n; i++) { h ^= p[i]; h *= UINT64_C(1099511628211); }
    return h;
}
