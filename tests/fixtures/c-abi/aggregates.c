#include <stddef.h>
#include <stdint.h>
#include <string.h>

typedef struct SlicePair { uint64_t location, length; } SlicePair;
typedef struct Mixed { int64_t i; double d; } Mixed;
typedef struct Small { uint32_t a, b; } Small;
typedef struct FloatPair { float x, y; } FloatPair;
typedef struct Point { double x, y; } Point;
typedef struct Size { double width, height; } Size;
typedef struct Rect { Point origin; Size size; } Rect;
typedef struct Triple { uint64_t a, b, c; } Triple;
typedef union Variant { uint64_t i; double d; } Variant;
typedef union WideUnion { SlicePair pair; uint64_t i; } WideUnion;

_Static_assert(sizeof(SlicePair) == 16 && _Alignof(SlicePair) == 8, "SlicePair");
_Static_assert(sizeof(Mixed) == 16 && _Alignof(Mixed) == 8, "Mixed");
_Static_assert(sizeof(Small) == 8 && _Alignof(Small) == 4, "Small");
_Static_assert(sizeof(FloatPair) == 8 && _Alignof(FloatPair) == 4, "FloatPair");
_Static_assert(sizeof(Point) == 16 && _Alignof(Point) == 8, "Point");
_Static_assert(sizeof(Size) == 16 && _Alignof(Size) == 8, "Size");
_Static_assert(sizeof(Rect) == 32 && _Alignof(Rect) == 8, "Rect");
_Static_assert(sizeof(Triple) == 24 && _Alignof(Triple) == 8, "Triple");
_Static_assert(sizeof(Variant) == 8 && _Alignof(Variant) == 8, "Variant");
_Static_assert(sizeof(WideUnion) == 16 && _Alignof(WideUnion) == 8, "WideUnion");
_Static_assert(offsetof(Rect, size.height) == 24, "Rect.size.height");

SlicePair c_make_pair(uint64_t loc, uint64_t len) { SlicePair r = { loc + 3, len + 5 }; return r; }
uint64_t c_pair_sum(SlicePair r) { return r.location * 10 + r.length; }
Mixed c_make_mixed(int64_t i, double d) { Mixed m = { i - 2, d + 0.5 }; return m; }
int64_t c_mixed_i(Mixed m) { return m.i; }
double c_mixed_d(Mixed m) { return m.d; }
Small c_make_small(uint32_t a, uint32_t b) { Small s = { a + 1, b + 2 }; return s; }
uint64_t c_small_sum(Small s) { return (uint64_t)s.a * 100 + s.b; }
FloatPair c_make_fp(float x, float y) { FloatPair p = { x + 1.0f, y + 2.0f }; return p; }
float c_fp_x(FloatPair p) { return p.x; }
float c_fp_y(FloatPair p) { return p.y; }
Point c_make_point(double x, double y) { Point p = { x + 0.25, y + 0.5 }; return p; }
double c_point_sum(Point p) { return p.x + p.y; }
Rect c_make_rect(double x, double y, double w, double h) { Rect r = {{ x, y }, { w, h }}; return r; }
double c_rect_sum(Rect r) { return r.origin.x + r.origin.y + r.size.width + r.size.height; }
Triple c_make_triple(uint64_t a, uint64_t b, uint64_t c) { Triple t = { a + 1, b + 2, c + 3 }; return t; }
uint64_t c_triple_sum(Triple t) { return t.a * 100 + t.b * 10 + t.c; }
Variant c_make_variant(uint64_t i) { Variant v; v.i = i + 7; return v; }
uint64_t c_variant_i(Variant v) { return v.i; }
WideUnion c_make_wide(SlicePair p, uint64_t i) { WideUnion w; w.pair.location = p.location + i; w.pair.length = p.length; return w; }
SlicePair c_wide_pair(WideUnion w) { return w.pair; }
int64_t c_reorder(int64_t a, int64_t b, int64_t c, int64_t d, int64_t e, SlicePair p, int64_t z) {
    return a + b + c + d + e + (int64_t)p.location + (int64_t)p.length * 10 + z * 100;
}
double c_hfa_mix(double a, double b, Point p, Size s, double t) {
    return a + b + p.x + p.y + s.width + s.height + t;
}
typedef SlicePair (*PairCb)(SlicePair, uint64_t);
typedef Point (*RectCb)(Rect);
SlicePair c_call_pair_cb(PairCb cb, SlicePair p, uint64_t d) { return cb(p, d); }
Point c_call_rect_cb(RectCb cb, Rect r) { return cb(r); }

extern SlicePair z_make_pair(uint64_t, uint64_t);
extern uint64_t z_pair_sum(SlicePair);
extern SlicePair z_pair_shift(SlicePair, uint64_t);
extern SlicePair z_pair_rev(SlicePair);
extern SlicePair z_local_pair(uint64_t, uint64_t);
extern Mixed z_make_mixed(int64_t, double);
extern int64_t z_mixed_i(Mixed);
extern double z_mixed_d(Mixed);
extern Small z_make_small(uint32_t, uint32_t);
extern uint64_t z_small_sum(Small);
extern FloatPair z_make_fp(float, float);
extern float z_fp_x(FloatPair);
extern float z_fp_y(FloatPair);
extern Point z_make_point(double, double);
extern double z_point_x(Point);
extern double z_point_y(Point);
extern Rect z_make_rect(double, double, double, double);
extern double z_rect_x(Rect);
extern double z_rect_h(Rect);
extern Point z_rect_origin(Rect);
extern Rect z_rect_shift(Rect, double);
extern Triple z_make_triple(uint64_t, uint64_t, uint64_t);
extern uint64_t z_triple_sum(Triple);
extern Variant z_make_variant(uint64_t);
extern uint64_t z_variant_i(Variant);
extern WideUnion z_make_wide(SlicePair, uint64_t);
extern SlicePair z_wide_pair(WideUnion);
extern uint64_t z_self_pair(uint64_t, uint64_t);
extern uint64_t z_call_c_make_pair(uint64_t, uint64_t);
extern int64_t z_call_c_mixed_i(int64_t, double);
extern double z_call_c_mixed_d(int64_t, double);
extern uint64_t z_call_c_small_sum(uint32_t, uint32_t);
extern float z_call_c_fp_x(float, float);
extern float z_call_c_fp_y(float, float);
extern double z_call_c_point_sum(double, double);
extern double z_call_c_rect_sum(double, double, double, double);
extern uint64_t z_call_c_triple_sum(uint64_t, uint64_t, uint64_t);
extern uint64_t z_call_c_variant_i(uint64_t);
extern uint64_t z_call_c_wide_pair(uint64_t, uint64_t, uint64_t);
extern int64_t z_reorder(int64_t, int64_t, int64_t, int64_t, int64_t, SlicePair, int64_t);
extern double z_hfa_mix(double, double, Point, Size, double);
extern SlicePair z_install_pair_cb(SlicePair, uint64_t);
extern Point z_install_rect_cb(Rect);
extern SlicePair z_indirect_pair_cb(PairCb, SlicePair, uint64_t);
extern Point z_indirect_rect_cb(RectCb, Rect);
extern uint64_t z_indirect_pair_sum(uint64_t (*)(SlicePair), SlicePair);

static SlicePair c_cb_pair(SlicePair p, uint64_t d) { p.location += d * 2; p.length += 1; return p; }
static Point c_cb_rect(Rect r) { Point p = { r.size.width, r.size.height }; return p; }

int main(void) {
    SlicePair p = z_make_pair(11, 23);
    if (p.location != 11 || p.length != 23) return 1;
    if (z_pair_sum(p) != 34) return 2;
    SlicePair s = z_pair_shift(p, 4);
    if (s.location != 15 || s.length != 23) return 3;
    SlicePair rv = z_pair_rev(p);
    if (rv.location != 23 || rv.length != 11) return 4;
    SlicePair lp = z_local_pair(9, 8);
    if (lp.location != 9 || lp.length != 10) return 5;

    Mixed m = z_make_mixed(-7, 2.25);
    if (m.i != -7 || m.d != 2.25 || z_mixed_i(m) != -7 || z_mixed_d(m) != 2.25) return 6;

    Small sm = z_make_small(4, 5);
    if (sm.a != 4 || sm.b != 5 || z_small_sum(sm) != 9) return 7;

    FloatPair fp = z_make_fp(1.5f, -2.25f);
    if (fp.x != 1.5f || fp.y != -2.25f || z_fp_x(fp) != 1.5f || z_fp_y(fp) != -2.25f) return 8;

    Point pt = z_make_point(1.5, -2.5);
    if (pt.x != 1.5 || pt.y != -2.5 || z_point_x(pt) != 1.5 || z_point_y(pt) != -2.5) return 9;

    Rect rc = z_make_rect(1.0, 2.0, 3.0, 4.0);
    if (rc.origin.x != 1.0 || rc.origin.y != 2.0 || rc.size.width != 3.0 || rc.size.height != 4.0) return 10;
    if (z_rect_x(rc) != 1.0 || z_rect_h(rc) != 4.0) return 11;
    Point ro = z_rect_origin(rc);
    if (ro.x != 1.0 || ro.y != 2.0) return 12;
    Rect rs = z_rect_shift(rc, 9.5);
    if (rs.origin.x != 9.5 || rs.origin.y != 2.0 || rs.size.height != 4.0) return 13;

    Triple tr = z_make_triple(1, 2, 3);
    if (tr.a != 1 || tr.b != 2 || tr.c != 3 || z_triple_sum(tr) != 6) return 14;

    Variant v = z_make_variant(41);
    if (v.i != 41 || z_variant_i(v) != 41) return 15;
    WideUnion w = z_make_wide(p, 10);
    if (w.pair.location != 21 || w.pair.length != 23) return 16;
    SlicePair wp = z_wide_pair(w);
    if (wp.location != 21 || wp.length != 23) return 17;

    if (z_self_pair(2, 3) != 5) return 35;
    if (z_call_c_make_pair(1, 2) != 4 * 10 + 7) return 18;
    if (z_call_c_mixed_i(10, 1.5) != 8) return 19;
    if (z_call_c_mixed_d(10, 1.5) != 2.0) return 20;
    if (z_call_c_small_sum(1, 2) != 204) return 21;
    if (z_call_c_fp_x(1.0f, 2.0f) != 2.0f || z_call_c_fp_y(1.0f, 2.0f) != 4.0f) return 22;
    if (z_call_c_point_sum(1.25, 1.5) != (1.5 + 2.0)) return 23;
    if (z_call_c_rect_sum(1.0, 2.0, 3.0, 4.0) != 10.0) return 24;
    if (z_call_c_triple_sum(1, 2, 3) != 2 * 100 + 4 * 10 + 6) return 25;
    if (z_call_c_variant_i(50) != 57) return 26;
    if (z_call_c_wide_pair(3, 4, 5) != 8 + 4) return 27;

    if (z_reorder(1, 2, 3, 4, 5, p, 6) != 1 + 2 + 3 + 4 + 5 + 11 + 230 + 600) return 28;
    if (z_hfa_mix(1.0, 2.0, pt, (Size){ 3.0, 4.0 }, 5.0) != 1 + 2 + 1.5 - 2.5 + 3 + 4 + 5) return 29;

    SlicePair cb = z_install_pair_cb(p, 5);
    if (cb.location != 16 || cb.length != 23) return 30;
    Point cr = z_install_rect_cb(rc);
    if (cr.x != 1.0 || cr.y != 2.0) return 31;
    SlicePair ip = z_indirect_pair_cb(c_cb_pair, p, 6);
    if (ip.location != 23 || ip.length != 24) return 32;
    Point ir = z_indirect_rect_cb(c_cb_rect, rc);
    if (ir.x != 3.0 || ir.y != 4.0) return 33;
    if (z_indirect_pair_sum(z_pair_sum, p) != 34) return 34;
    return 0;
}
