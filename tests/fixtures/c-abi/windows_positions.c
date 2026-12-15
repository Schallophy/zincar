#include <stdint.h>
#include <string.h>

#ifdef ZCR_SURROGATE
#define ABI __attribute__((ms_abi))
#else
#define ABI
#endif

extern ABI double z_positions(int8_t, float, uint32_t *, double, int16_t, float, uint32_t *, double);
extern ABI uint32_t z_wide(uint32_t *);
extern ABI int64_t z_words(int8_t, uint8_t, int16_t, uint16_t, int32_t, uint32_t, int64_t, uint64_t);

static float f32(uint32_t x) { float r; memcpy(&r, &x, sizeof(r)); return r; }
static double f64(uint64_t x) { double r; memcpy(&r, &x, sizeof(r)); return r; }
static uint32_t b32(float x) { uint32_t r; memcpy(&r, &x, sizeof(r)); return r; }
static uint64_t b64(double x) { uint64_t r; memcpy(&r, &x, sizeof(r)); return r; }

ABI double c_positions(int8_t a, float b, uint32_t *p, double d,
                       int16_t e, float f, uint32_t *q, double h) {
    if (a != INT8_MIN || b32(b) != UINT32_C(0x80000000) || !p || *p != 40 ||
        b64(d) != UINT64_C(0x7ff8000012345678) || e != INT16_MIN ||
        b32(f) != UINT32_C(0x7fc12345) || p != q) return f64(0);
    *q = 42;
    return h;
}

ABI uint32_t c_bump(uint32_t *p) { if (p) ++*p; return p ? *p : 0; }

int main(void) {
    uint32_t p = 40;
    const uint64_t bits = UINT64_C(0x8000000000000000);
    double v = z_positions(INT8_MIN, f32(UINT32_C(0x80000000)), &p,
                           f64(UINT64_C(0x7ff8000012345678)), INT16_MIN,
                           f32(UINT32_C(0x7fc12345)), &p, f64(bits));
    if (b64(v) != bits || p != 42) return 1;
    if (z_wide(&p) != 50 || p != 43 || z_wide(0) != 7) return 2;
    if (z_words(INT8_MIN, UINT8_MAX, INT16_MIN, UINT16_MAX, INT32_MIN,
                UINT32_MAX, -7, UINT64_MAX) != 42) return 3;
    return 0;
}
