#include <stdarg.h>
#include <stddef.h>
#include <stdint.h>

typedef enum Color { Red = 1, Green = 2, Blue = 7 } Color;
typedef struct Inner { int32_t a, b; } Inner;
typedef struct Arrays { uint8_t tag; int32_t vals[3]; Inner inner[2]; } Arrays;
typedef struct __attribute__((packed)) Packed { uint8_t a; int32_t b; uint16_t c; } Packed;
typedef struct Aligned { uint8_t a; int64_t b; } __attribute__((aligned(16))) Aligned;
typedef struct Vec { double x, y; float f; } Vec;
typedef struct ColorBox { Color c; int32_t x; } ColorBox;

_Static_assert(sizeof(Arrays) == 32 && _Alignof(Arrays) == 4, "Arrays");
_Static_assert(sizeof(Packed) == 7 && _Alignof(Packed) == 1, "Packed");
_Static_assert(offsetof(Packed, b) == 1 && offsetof(Packed, c) == 5, "Packed offsets");
_Static_assert(sizeof(Aligned) == 16 && _Alignof(Aligned) == 16, "Aligned");
_Static_assert(offsetof(Aligned, b) == 8, "Aligned.b");

int32_t c_enum_take(Color c) { return (int32_t)c; }
Color c_enum_make(void) { return Green; }
int32_t c_enum_field(ColorBox b) { return (int32_t)b.c + b.x; }
int64_t c_arrays_sum(Arrays a) {
    return a.tag + a.vals[0] * 100 + a.vals[1] * 1000 + a.vals[2] * 10000 +
           a.inner[0].a + a.inner[0].b + a.inner[1].a + a.inner[1].b;
}
Arrays c_arrays_make(void) {
    Arrays a = { 2, { 3, 4, 5 }, { { 6, 7 }, { 8, 9 } } };
    return a;
}
int32_t c_packed_take(Packed p) { return p.a + p.b + p.c; }
Packed c_packed_make(void) { Packed p = { 2, 30, 400 }; return p; }
int64_t c_aligned_take(Aligned a) { return a.a + a.b; }
Aligned c_aligned_make(void) { Aligned a = { 5, 600 }; return a; }
double c_vec_sum(Vec v) { return v.x + v.y + (double)v.f; }
Vec c_vec_make(double x) { Vec v = { x, x + 1.0, 2.5f }; return v; }
double c_scale_fp(double *p, float *q) { return *p + (double)*q; }
void c_fill_fp(double *out, float *out2) { *out = 7.5; *out2 = 1.25f; }
int64_t c_var_sum(int32_t n, ...) {
    va_list ap; va_start(ap, n); int64_t s = 0;
    for (int32_t i = 0; i < n; i++) { s += va_arg(ap, int); }
    va_end(ap); return s;
}
int64_t c_var_mix(int32_t n, ...) {
    va_list ap; va_start(ap, n); int64_t s = 0;
    for (int32_t i = 0; i < n; i++) {
        if (i == 0) { s += va_arg(ap, int); }
        else { s += (int64_t)va_arg(ap, double); }
    }
    va_end(ap); return s;
}
int32_t c_var_text(const char *s, ...) {
    va_list ap; va_start(ap, s);
    int32_t n = va_arg(ap, int);
    double d = va_arg(ap, double);
    va_end(ap);
    return (s[0] == 'o' && s[1] == 'k') ? n + (int32_t)d : 0;
}

extern int32_t z_enum(void);
extern Color z_enum_make(void);
extern Arrays z_arrays_make(int32_t);
extern int64_t z_arrays_sum(Arrays);
extern Arrays z_arrays_copy(Arrays);
extern int64_t z_arrays_call(int32_t);
extern int64_t z_packed(void);
extern Packed z_packed_make(uint8_t, int32_t, uint16_t);
extern int32_t z_packed_take(Packed);
extern int32_t z_packed_call(Packed);
extern Aligned z_aligned_make(uint8_t, int64_t);
extern int64_t z_aligned_call(Aligned);
extern double z_float_math(double, double);
extern float z_float_f32(float);
extern double z_float_vec(Vec);
extern double z_float_call(double, float, Vec);
extern Vec z_float_make(Vec);
extern int64_t z_float_cast(double);
extern double z_float_ptr(double *, float *, Vec);
extern double z_float_local(void);
extern double z_float_forward(double *, float *);
extern int64_t z_var(void);

int main(void) {
    if (z_enum() != (7 + 2 + 2 + (1 + 5) + 2)) return 1;
    if (z_enum_make() != Blue) return 2;
    Arrays a = z_arrays_make(5);
    if (a.tag != 7 || a.vals[0] != 5 || a.vals[1] != 6 || a.vals[2] != 7) return 3;
    if (a.inner[0].a != 1 || a.inner[1].b != 4) return 4;
    if (z_arrays_sum(a) != 7 + 5 + 7 + 4) return 5;
    Arrays b = z_arrays_copy(a);
    if (b.vals[0] != 10 || b.vals[1] != 20 || b.vals[2] != 30 || b.inner[0].b != 9) return 6;
    if (z_arrays_call(1) != (c_arrays_sum((Arrays){7,{1,2,3},{{1,2},{3,4}}}) +
                             c_arrays_sum((Arrays){2,{3,4,5},{{6,7},{8,9}}}))) return 7;
    if (z_packed() != 7 + 16 * 100 + 1 * 10000 + 16 * 1000000 + 1 * 100000000 + 5 * 10000000000LL) return 8;
    Packed p = z_packed_make(1, 20, 300);
    if (p.a != 1 || p.b != 20 || p.c != 300) return 9;
    if (z_packed_take(p) != 321) return 10;
    if (z_packed_call(p) != 321 + 432) return 11;
    Aligned al = z_aligned_make(4, 500);
    if (al.a != 4 || al.b != 500) return 12;
    if (z_aligned_call(al) != (504 + 605)) return 13;
    if (z_float_math(1.0, 2.0) != 7.625) return 14;
    if (z_float_f32(2.0f) != 5.5f) return 15;
    Vec v = { 1.5, 2.5, 3.5f };
    if (z_float_vec(v) != 1.5 + 2.5 + 4.5 + 3.5) return 16;
    if (z_float_call(1.0, 2.0f, v) != (2.0 + 3.0 + 2.5 + 2.0 + 2.5 + 3.0)) return 17;
    Vec w = z_float_make(v);
    if (w.x != 3.0 || w.y != 2.5 || w.f != 3.0f) return 18;
    if (z_float_cast(7.9) != 14) return 19;
    double x = 3.0; float y = 2.5f;
    if (z_float_ptr(&x, &y, v) != (6.0 + 3.5 + 1.5)) return 20;
    if (x != 6.0 || y != 3.5f) return 21;
    if (z_float_local() != 8.75) return 22;
    if (z_float_forward(&x, &y) != 9.5) return 23;
    if (z_var() != (60 + 10 + (7 + 1 + 2) + 6)) return 24;
    return 0;
}
