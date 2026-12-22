#include <stddef.h>
#include <stdint.h>

struct Inner { uint8_t a; int32_t b; };
struct Nested { struct Inner inner; uint16_t tag; };
union Value { int64_t i; double d; uint8_t bytes[8]; };
struct Complex {
    uint8_t a; int32_t b; uint16_t c; uint64_t d;
    struct Inner inner; union Value value; struct Nested arr[2];
    int32_t *ptr; const char *name; void *handle; float f; double g;
};
struct Link { struct Link *next; int32_t value; };
struct Views { const char *text; const char *ctext; const uint8_t *bytes; void *handle; };

_Static_assert(sizeof(struct Inner) == 8, "Inner size");
_Static_assert(_Alignof(struct Inner) == 4, "Inner align");
_Static_assert(sizeof(struct Nested) == 12, "Nested size");
_Static_assert(_Alignof(struct Nested) == 4, "Nested align");
_Static_assert(sizeof(union Value) == 8, "Value size");
_Static_assert(_Alignof(union Value) == 8, "Value align");
_Static_assert(sizeof(struct Complex) == 104, "Complex size");
_Static_assert(_Alignof(struct Complex) == 8, "Complex align");
_Static_assert(sizeof(struct Link) == 16, "Link size");
_Static_assert(_Alignof(struct Link) == 8, "Link align");
_Static_assert(sizeof(struct Views) == 32, "Views size");
_Static_assert(_Alignof(struct Views) == 8, "Views align");
_Static_assert(offsetof(struct Complex, b) == 4, "Complex.b");
_Static_assert(offsetof(struct Complex, inner) == 24, "Complex.inner");
_Static_assert(offsetof(struct Complex, inner.b) == 28, "Complex.inner.b");
_Static_assert(offsetof(struct Complex, arr) == 40, "Complex.arr");
_Static_assert(offsetof(struct Complex, g) == 96, "Complex.g");
_Static_assert(offsetof(struct Nested, tag) == 8, "Nested.tag");
_Static_assert(offsetof(union Value, d) == 0, "Value.d");
_Static_assert(offsetof(struct Link, value) == 8, "Link.value");
_Static_assert(offsetof(struct Views, bytes) == 16, "Views.bytes");

extern int64_t z_size_inner(void);
extern int64_t z_align_inner(void);
extern int64_t z_size_nested(void);
extern int64_t z_align_nested(void);
extern int64_t z_size_value(void);
extern int64_t z_align_value(void);
extern int64_t z_size_complex(void);
extern int64_t z_align_complex(void);
extern int64_t z_size_link(void);
extern int64_t z_align_link(void);
extern int64_t z_size_views(void);
extern int64_t z_align_views(void);
extern int64_t z_offset_complex_b(void);
extern int64_t z_offset_complex_inner(void);
extern int64_t z_offset_complex_inner_b(void);
extern int64_t z_offset_complex_arr(void);
extern int64_t z_offset_complex_g(void);
extern int64_t z_offset_nested_tag(void);
extern int64_t z_offset_value_d(void);
extern int64_t z_offset_link_value(void);
extern int64_t z_offset_views_bytes(void);
extern int64_t z_array_bound(void);
extern int64_t z_alloc_capacity(void);
extern int64_t z_fill_complex(struct Complex *, int32_t *);
extern int64_t z_read_complex(struct Complex *);
extern void z_call_c_fill(struct Complex *, int32_t);
extern int64_t z_call_c_read(struct Complex *);
extern void z_pass_ptr(struct Complex *);
extern void z_set_float(struct Complex *, float, double);
extern float z_get_float(struct Complex *);
extern int64_t z_read_ptr(struct Complex *);
extern void z_forward_inner(struct Inner *);
extern int64_t z_link_sum(struct Link *);
extern void z_link_set_next(struct Link *, struct Link *);
extern struct Link *z_link_forward(struct Link *, int64_t);
extern struct Link *z_link_self(struct Link *);
extern void z_cb(struct Inner *, int32_t);
extern void z_callback_install(struct Inner *, int32_t);
extern void z_indirect_cb(void (*)(struct Inner *, int32_t), struct Inner *, int32_t);
extern int64_t z_views_ok(struct Views *);
extern void z_set_views(struct Views *, const char *, const char *, const uint8_t *);

static int32_t seen_i32;
static int32_t took_i32;
static struct Inner *seen_inner;
typedef void (*inner_cb)(struct Inner *, int32_t);

void c_take_i32(int32_t *p) { if (p) took_i32 = *p; }
void c_take_inner(struct Inner *p) { if (p) seen_i32 = p->b; }
void c_invoke_inner(inner_cb cb, struct Inner *p, int32_t delta) { cb(p, delta); }
struct Link *c_link_next(struct Link *p, int64_t forward) { return forward ? p : NULL; }

void c_fill_complex(struct Complex *p, int32_t seed) {
    if (!p) return;
    p->a = 33;
    p->b = seed;
    p->c = 65000;
    p->d = UINT64_C(9000000000);
    p->inner.a = 8;
    p->inner.b = -77;
    p->value.i = -123456789;
    p->arr[0].inner.a = 1;
    p->arr[0].inner.b = 2;
    p->arr[0].tag = 3;
    p->arr[1].inner.a = 4;
    p->arr[1].inner.b = 5;
    p->arr[1].tag = 6;
    p->ptr = NULL;
    p->name = "from-c";
    p->handle = NULL;
    p->f = 1.5f;
    p->g = 2.25;
}

int64_t c_read_complex(struct Complex *p) {
    if (!p) return -1;
    return p->a + p->b + p->c + p->inner.a + p->inner.b + p->arr[0].tag + p->arr[1].inner.b;
}

static int str_eq(const char *a, const char *b) {
    if (!a || !b) return 0;
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

static void c_local_cb(struct Inner *p, int32_t v) {
    if (p) p->b += v;
}

int main(void) {
    if (z_size_inner() != (int64_t)sizeof(struct Inner) || z_align_inner() != (int64_t)_Alignof(struct Inner)) return 1;
    if (z_size_nested() != (int64_t)sizeof(struct Nested) || z_align_nested() != (int64_t)_Alignof(struct Nested)) return 2;
    if (z_size_value() != (int64_t)sizeof(union Value) || z_align_value() != (int64_t)_Alignof(union Value)) return 3;
    if (z_size_complex() != (int64_t)sizeof(struct Complex) || z_align_complex() != (int64_t)_Alignof(struct Complex)) return 4;
    if (z_size_link() != (int64_t)sizeof(struct Link) || z_align_link() != (int64_t)_Alignof(struct Link)) return 5;
    if (z_size_views() != (int64_t)sizeof(struct Views) || z_align_views() != (int64_t)_Alignof(struct Views)) return 6;
    if (z_offset_complex_b() != (int64_t)offsetof(struct Complex, b)) return 7;
    if (z_offset_complex_inner() != (int64_t)offsetof(struct Complex, inner)) return 8;
    if (z_offset_complex_inner_b() != (int64_t)offsetof(struct Complex, inner.b)) return 9;
    if (z_offset_complex_arr() != (int64_t)offsetof(struct Complex, arr)) return 10;
    if (z_offset_complex_g() != (int64_t)offsetof(struct Complex, g)) return 11;
    if (z_offset_nested_tag() != (int64_t)offsetof(struct Nested, tag)) return 12;
    if (z_offset_value_d() != 0 || z_offset_value_d() != (int64_t)offsetof(union Value, d)) return 13;
    if (z_offset_link_value() != (int64_t)offsetof(struct Link, value)) return 14;
    if (z_offset_views_bytes() != (int64_t)offsetof(struct Views, bytes)) return 15;
    if (z_array_bound() != 8 || z_alloc_capacity() != 104) return 16;

    struct Complex c;
    int32_t q = 42;
    int64_t r = z_fill_complex(&c, &q);
    if (r != 6 + -42 + 9 + 2) return 17;
    if (c.a != 9 || c.b != -123456 || c.c != 54321 || c.d != UINT64_C(7000000000)) return 18;
    if (c.inner.a != 7 || c.inner.b != -42) return 19;
    if (c.value.i != INT64_C(1234567890123)) return 20;
    if (c.arr[0].inner.a != 1 || c.arr[0].inner.b != 2 || c.arr[0].tag != 3) return 21;
    if (c.arr[1].inner.a != 4 || c.arr[1].inner.b != 5 || c.arr[1].tag != 6) return 22;
    if (c.ptr != &q || !str_eq(c.name, "zincar") || c.handle != NULL) return 23;
    if (z_read_complex(&c) != 9 + -123456 + 54321 + 7 + -42 + 3 + 5) return 24;
    if (z_read_complex(NULL) != -1 || z_fill_complex(NULL, NULL) != -1) return 25;
    if (c.value.bytes[0] != 0xcb || c.value.bytes[7] != 0x00) return 26;

    z_call_c_fill(&c, -55);
    if (c.a != 33 || c.b != -55 || c.c != 65000 || c.d != UINT64_C(9000000000)) return 27;
    if (c.inner.a != 8 || c.inner.b != -77 || c.value.i != -123456789) return 28;
    if (c.arr[0].tag != 3 || c.arr[1].inner.b != 5 || c.ptr != NULL) return 29;
    if (!str_eq(c.name, "from-c") || c.f != 1.5f || c.g != 2.25) return 30;
    if (z_call_c_read(&c) != 33 + -55 + 65000 + 8 + -77 + 3 + 5) return 31;
    if (z_call_c_read(NULL) != -1) return 32;

    z_set_float(&c, 3.5f, -4.75);
    if (c.f != 3.5f || c.g != -4.75 || z_get_float(&c) != 3.5f) return 33;

    c.ptr = &q;
    if (z_read_ptr(&c) != 42) return 34;
    z_pass_ptr(&c);
    if (took_i32 != 42) return 49;
    c.ptr = NULL;
    if (z_read_ptr(&c) != 0 || z_read_ptr(NULL) != -1) return 35;

    struct Inner in = { 11, 100 };
    z_forward_inner(&in);
    if (seen_i32 != 100) return 36;
    z_cb(&in, 7);
    if (in.b != 107) return 37;
    z_callback_install(&in, 13);
    if (in.b != 120) return 38;
    z_indirect_cb(c_local_cb, &in, 5);
    if (in.b != 125) return 39;
    seen_inner = NULL;
    c_invoke_inner(z_cb, &in, 5);
    if (in.b != 130 || seen_inner != NULL) return 40;

    struct Link a, b;
    a.next = &b; a.value = 10;
    b.next = NULL; b.value = 32;
    if (z_link_sum(&a) != 42 || z_link_sum(NULL) != -1) return 41;
    if (z_link_forward(&a, 1) != &a || z_link_forward(&a, 0) != NULL) return 42;
    if (z_link_self(&a) != &a || z_link_self(NULL) != NULL) return 50;
    z_link_set_next(&a, NULL);
    if (a.next != NULL) return 43;
    z_link_set_next(&a, &b);
    if (a.next != &b) return 44;

    const uint8_t bytes[2] = { 9, 4 };
    struct Views v;
    v.text = "alpha";
    v.ctext = "beta";
    v.bytes = bytes;
    v.handle = &in;
    if (z_views_ok(&v) != ('l' + 'b' + 4 + 1)) return 45;
    if (z_views_ok(NULL) != -1) return 46;
    z_set_views(&v, "xy", "zw", bytes);
    if (!str_eq(v.text, "xy") || !str_eq(v.ctext, "zw") || v.bytes != bytes || v.handle != NULL) return 47;
    if (z_views_ok(&v) != ('y' + 'z' + 4)) return 48;

    return 0;
}
