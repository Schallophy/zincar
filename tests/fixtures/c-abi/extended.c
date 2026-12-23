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
int32_t c_aligned_address(const void *p) { return ((uintptr_t)p & 15u) == 0; }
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
extern int32_t z_aligned_address(void);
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


typedef struct __attribute__((aligned(16))) DeclAligned { uint8_t a; uint64_t b; } DeclAligned;
typedef struct Flex { int32_t n; uint8_t data[]; } Flex;
typedef struct FlexWords { uint8_t tag; int32_t vals[]; } FlexWords;
typedef struct Zero { uint8_t a; int32_t z[0]; uint16_t b; } Zero;
typedef struct Bits { uint32_t a:3; uint32_t b:5; int32_t c:5; uint64_t d:40; uint64_t e:20; } Bits;
typedef struct __attribute__((packed)) PackedBits { uint8_t x:3; uint32_t y:20; int16_t z:9; } PackedBits;
typedef struct __attribute__((packed)) ZeroBits { uint8_t a:3; uint32_t :0; uint8_t b:2; } ZeroBits;
typedef union BitUnion { uint16_t a:10; uint32_t b:20; } BitUnion;
typedef struct Deep { int32_t val; int32_t **pp; struct Deep *next; } Deep;
typedef struct Pair { int64_t a, b; } Pair;
typedef struct Big { int64_t a, b, c; } Big;
typedef struct F2 { double x, y; } F2;

int64_t c_decl_call(DeclAligned a) { return (int64_t)a.a * 100 + (int64_t)a.b; }
int64_t c_bits_take(Bits *p, uint32_t v, int32_t q) {
    int64_t old = (int64_t)p->a + p->b + p->c + (int64_t)p->d + p->e;
    p->a = v & 7u; p->b = (v >> 3) & 31u; p->c = q;
    p->d = (p->d + 1) & 0xffffffffffULL; p->e = p->e + 2;
    return old + (int64_t)p->a + p->b + p->c + (int64_t)p->d + p->e;
}
Bits c_bits_make(void) {
    Bits b = { 5, 17, -7, 1000000000000ULL, 12345 };
    return b;
}
int32_t c_out_ptr(int32_t **out, int32_t *v) { *out = v; return 0; }
void c_bump_ptr2(int32_t **pp) { (*pp)[0] += 2; }
int32_t **c_choose_ptr2(int32_t mode, int32_t **p, int32_t **q) { return mode == 1 ? p : (mode == 2 ? q : NULL); }
int32_t c_deep_check(Deep *d, int32_t **out) { return d->val + **out + (d->next ? d->next->val : 0); }
int32_t c_cb_ptr2(void (*cb)(int32_t **), int32_t **p) { cb(p); return **p; }
int64_t c_take_vfp(int64_t (*cb)(int32_t, ...), int32_t n) { return cb(n, 4, 5); }
int64_t c_use_vfp2(int64_t (*cb)(Pair, int32_t, ...), Pair p) { return cb(p, 2, 4, 5); }
int64_t c_fix_pair(Pair p, int32_t n, ...) {
    va_list ap; va_start(ap, n); int64_t s = p.a * 100 + p.b * 10;
    for (int32_t i = 0; i < n; i++) { s += va_arg(ap, int); }
    va_end(ap); return s;
}
Pair c_ret_pair(int32_t n, ...) {
    va_list ap; va_start(ap, n); Pair p = {0, 0};
    for (int32_t i = 0; i < n; i++) { p.a += va_arg(ap, int); p.b += 1; }
    va_end(ap); return p;
}
int64_t c_var_pair(int32_t n, ...) {
    va_list ap; va_start(ap, n); int64_t s = 0;
    for (int32_t i = 0; i < n; i++) { Pair p = va_arg(ap, Pair); s += p.a * 10 + p.b; }
    va_end(ap); return s;
}
Pair c_var_pair_mix(int32_t n, ...) {
    va_list ap; va_start(ap, n); Pair r = {0, 0};
    for (int32_t i = 0; i < n; i++) {
        if (i == 0) { r.a += va_arg(ap, int); }
        else { Pair p = va_arg(ap, Pair); r.a += p.a; r.b += p.b; }
    }
    va_end(ap); return r;
}
int64_t c_var_big(int32_t n, ...) {
    va_list ap; va_start(ap, n); int64_t s = 0;
    for (int32_t i = 0; i < n; i++) { Big b = va_arg(ap, Big); s += b.a * 100 + b.b * 10 + b.c; }
    va_end(ap); return s;
}
Big c_ret_big(int32_t n, ...) {
    va_list ap; va_start(ap, n); Big r = {0, 0, 0};
    for (int32_t i = 0; i < n; i++) { Big b = va_arg(ap, Big); r.a += b.a; r.b += b.b; r.c += b.c; }
    va_end(ap); r.a += 10; return r;
}
double c_var_f2(int32_t n, ...) {
    va_list ap; va_start(ap, n); double s = 0;
    for (int32_t i = 0; i < n; i++) { F2 f = va_arg(ap, F2); s += f.x + f.y; }
    va_end(ap); return s;
}

extern double z_float_globals(double);
extern double z_float_arrays(double);
extern double z_float_record(float, double);
extern DeclAligned z_decl_make(uint8_t, uint64_t);
extern int64_t z_decl_call(DeclAligned);
extern uint8_t z_flex_read(Flex *, int32_t);
extern void z_flex_write(Flex *, int32_t, uint8_t);
extern int64_t z_flex_sum(FlexWords *);
extern int64_t z_flex_sizes(void);
extern Bits z_bits_make(void);
extern int64_t z_bits_rw(Bits *, uint32_t);
extern int64_t z_bits_call(Bits);
extern int64_t z_bits_other(void);
extern int64_t z_bits_sizes(void);
extern int64_t z_bits_scale(void);
extern int32_t z_ptr2_local(int32_t);
extern int32_t z_ptr2_nested(int32_t);
extern int32_t **z_ptr2_choose(int32_t, int32_t **, int32_t **);
extern int32_t z_ptr2_cb(int32_t **);
extern void z_ptr2_set(int32_t **);
extern int32_t z_ptr2_deep(Deep *);
extern int32_t z_addr_c_agg(int32_t);
extern double z_float_ptr2(double);
extern int32_t z_var_export(int32_t, ...);
extern int32_t z_var_export_call(int32_t);
extern int64_t z_var_fp(void);
extern int64_t z_var_fix(void);
extern int64_t z_var_ret(void);
extern int64_t z_var_pair(void);
extern int64_t z_var_pair_mix(void);
extern int64_t z_var_big(void);
extern double z_var_f2(void);
extern Pair z_var_result_export(int32_t, ...);
extern int64_t z_var_pair_param(Pair, int32_t, ...);
extern int64_t z_var_fp_ret(void);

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
    if (z_aligned_address() != 1) return 64;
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

    if (z_float_globals(2.0) != 5.25) return 25;
    if (z_float_arrays(1.0) != 18.5) return 26;
    if (z_float_record(2.5f, 3.0) != 19.5) return 27;
    DeclAligned da = z_decl_make(2, 300);
    if (da.a != 2 || da.b != 300 || z_decl_call(da) != 500) return 28;
    if (sizeof(DeclAligned) != 16 || _Alignof(DeclAligned) != 16 || offsetof(DeclAligned, b) != 8) return 29;
    struct { int32_t n; uint8_t data[8]; } fb = { 4, { 1, 2, 3, 4 } };
    if (z_flex_read((Flex *)&fb, 2) != 3) return 30;
    z_flex_write((Flex *)&fb, 2, 9);
    if (fb.data[2] != 9) return 31;
    struct { uint8_t tag; int32_t vals[3]; } fw = { 1, { 10, 20, 30 } };
    if (z_flex_sum((FlexWords *)&fw) != 40) return 32;
    if (sizeof(Flex) != 4 || _Alignof(Flex) != 4 || offsetof(Flex, data) != 4) return 33;
    if (sizeof(FlexWords) != 4 || _Alignof(FlexWords) != 4 || offsetof(FlexWords, vals) != 4) return 34;
    if (sizeof(Zero) != 8 || _Alignof(Zero) != 4 || offsetof(Zero, z) != 4 || offsetof(Zero, b) != 4) return 35;
    int64_t flex_want = (int64_t)sizeof(DeclAligned) + (int64_t)sizeof(Flex) * 100 +
        (int64_t)sizeof(FlexWords) * 10000 + (int64_t)sizeof(Zero) * 1000000 +
        (int64_t)_Alignof(DeclAligned) * 100000000 + (int64_t)_Alignof(Zero) * 10000000000LL +
        (int64_t)offsetof(DeclAligned, b) * 1000000000000LL +
        (int64_t)offsetof(Flex, data) * 100000000000000LL +
        (int64_t)offsetof(FlexWords, vals) * 10000000000000000LL +
        (int64_t)offsetof(Zero, z) * 100000000000000000LL +
        (int64_t)offsetof(Zero, b) * 1000000000000000000LL;
    if (z_flex_sizes() != flex_want) return 36;
    Bits bm = z_bits_make();
    if (bm.a != 5 || bm.b != 17 || bm.c != -7 || bm.d != 1000000000000ULL || bm.e != 12345) return 37;
    Bits br = bm; int64_t old_b = (int64_t)br.a + br.b + br.c + (int64_t)br.d + br.e;
    if (z_bits_rw(&br, 6) != old_b + 6 + 9 - 4 + 123456789012LL + 777) return 38;
    if (br.a != 6 || br.b != 9 || br.c != -4 || br.d != 123456789012ULL || br.e != 777) return 39;
    Bits pcall = { 1, 2, -3, 100, 20 }; Bits pcopy = pcall;
    int64_t take = c_bits_take(&pcopy, 6, -3);
    int64_t call_want = take + pcopy.a + pcopy.b + (int64_t)pcopy.d;
    if (z_bits_call(pcall) != call_want) return 40;
    uint32_t qy = ((((uint32_t)0xabcde) + 1u) & 0xfffffu);
    uint32_t ub = (((uint32_t)0xabcde) & ~0x3ffu) | 700u;
    if (z_bits_other() != (int64_t)5 + qy + 77 + 3 + 1 + 700 + ub) return 41;
    int64_t bits_want = (int64_t)sizeof(Bits) + (int64_t)sizeof(PackedBits) * 100 +
        (int64_t)sizeof(ZeroBits) * 10000 + (int64_t)sizeof(BitUnion) * 1000000 +
        (int64_t)_Alignof(Bits) * 100000000 + (int64_t)_Alignof(PackedBits) * 10000000000LL +
        (int64_t)_Alignof(BitUnion) * 1000000000000LL;
    if (z_bits_sizes() != bits_want) return 42;
    int64_t scale_want = (int64_t)sizeof(PackedBits) * 1000 + (int64_t)sizeof(ZeroBits) * 100000 +
        (int64_t)sizeof(BitUnion) * 10000000;
    if (z_bits_scale() != scale_want) return 43;
    if (z_ptr2_local(5) != 14) return 44;
    if (z_ptr2_nested(4) != 18) return 45;
    int32_t pxv = 1, pyv = 2; int32_t *px = &pxv, *py = &pyv;
    if (z_ptr2_choose(1, &px, &py) != &px || z_ptr2_choose(2, &px, &py) != NULL ||
        z_ptr2_choose(3, &px, &py) != NULL) return 46;
    int32_t cbv = 30; int32_t *cbp = &cbv; int32_t *cba[1] = { cbp }; int32_t **pp = cba;
    if (z_ptr2_cb(pp) != 32 || cbv != 32) return 47;
    int32_t dv = 30; int32_t *dp = &dv; int32_t *da_arr[1] = { dp }; int32_t **dpp = da_arr;
    Deep n2 = { 7, NULL, NULL }; Deep nn = { 5, dpp, &n2 };
    if (z_ptr2_deep(&nn) != 61 || nn.val != 6) return 48;
    if (sizeof(Deep) != 24 || _Alignof(Deep) != 8 || offsetof(Deep, next) != 16) return 49;
    if (z_addr_c_agg(4) != 8) return 50;
    if (z_float_ptr2(2.0) != 3.5) return 51;
    if (z_var_export(5, 1, 2, 3) != 6 || z_var_export(7) != 77) return 52;
    if (z_var_export_call(5) != 83) return 53;
    if (z_var_fp() != 540) return 54;
    if (z_var_fix() != 370) return 55;
    if (z_var_ret() != 13) return 56;
    if (z_var_pair() != 78) return 57;
    if (z_var_pair_mix() != 22) return 58;
    if (z_var_big() != 139) return 59;
    if (z_var_f2() != 4.0) return 60;
    Pair zp = z_var_result_export(4, 1, 2, 3);
    if (zp.a != 5 || zp.b != 9) return 61;
    Pair vpp = { 2, 3 };
    if (z_var_pair_param(vpp, 4, 1, 2, 3) != 27) return 63;
    if (z_var_fp_ret() != 17) return 62;
    return 0;
}
