#include <stddef.h>
#include <stdint.h>

typedef struct { int id; int64_t add; } Win;
static Win wins[2] = { {10, 100}, {20, 200} };
typedef int64_t (*CB)(int64_t, void *);
typedef int64_t (*VoidCB)(void);
typedef float (*F32CB)(float);
typedef double (*F64CB)(double);
typedef int64_t (*ManyCB)(int64_t, int64_t, int64_t, int64_t,
                          int64_t, int64_t, int64_t, int64_t);
static CB saved_cb;
static void *saved_w;

static uint64_t b32(float x) { uint32_t r; __builtin_memcpy(&r, &x, 4); return r; }
static uint64_t b64(double x) { uint64_t r; __builtin_memcpy(&r, &x, 8); return r; }
static float f32(uint32_t x) { float r; __builtin_memcpy(&r, &x, 4); return r; }
static double f64(uint64_t x) { double r; __builtin_memcpy(&r, &x, 8); return r; }

static uint64_t fnv(const uint8_t *p, int64_t n) {
    uint64_t h = UINT64_C(1469598103934665603);
    if (!p) return UINT64_MAX;
    for (int64_t i = 0; i < n; i++) { h ^= p[i]; h *= UINT64_C(1099511628211); }
    return h;
}

static int str_eq(const char *a, const char *b) {
    if (!a || !b) return 0;
    while (*a && *a == *b) { a++; b++; }
    return *a == *b;
}

static int bytes_eq(const uint8_t *p, int64_t n, const uint8_t *want, int64_t wn) {
    if (!p || n != wn) return 0;
    for (int64_t i = 0; i < n; i++) if (p[i] != want[i]) return 0;
    return 1;
}

void *c_open(int32_t x) { return x == 0 ? &wins[0] : &wins[1]; }
int64_t c_read_window(void *w) { Win *p = (Win *)w; return p ? p->id : -1; }
int64_t c_sum_window(void *w, int64_t a) { Win *p = (Win *)w; return p ? p->add + a : -999; }
uint64_t c_strlen(const char *s) {
    if (!s) return UINT64_MAX;
    uint64_t n = 0;
    while (s[n]) n++;
    return n;
}
uint64_t c_hash_bytes(const uint8_t *p, int64_t n) { return fnv(p, n); }

static const char msg[] = "hello from C";
const char *c_get_msg(void) { return msg; }
int64_t c_check_msg(const char *s) { return s && str_eq(s, msg) ? 42 : 0; }

static const uint8_t buf[] = {1, 0, 2, 3};
const uint8_t *c_get_buf(void) { return buf; }
const uint8_t *c_get_null_buf(void) { return NULL; }
int64_t c_check_buf(const uint8_t *p, int64_t n) { return bytes_eq(p, n, buf, 4) ? 42 : 0; }

void c_register(CB cb, void *w) { saved_cb = cb; saved_w = w; }
int64_t c_invoke(int64_t v) { return saved_cb ? saved_cb(v, saved_w) : -1000; }
CB c_get_cb(void) { return saved_cb; }
int64_t c_call_cb(CB cb, int64_t v, void *w) { return cb ? cb(v, w) : -1001; }
float c_apply_f32(F32CB cb, float x) { return cb(x); }
double c_apply_f64(F64CB cb, double x) { return cb(x); }
int64_t c_call_void(VoidCB cb) { return cb ? cb() : -1002; }
int64_t c_call_many(ManyCB cb, int64_t base) {
    return cb(base, base + 1, base + 2, base + 3,
              base + 4, base + 5, base + 6, base + 7);
}

extern void *z_handle_identity(void *);
extern void *z_null_handle(void);
extern int64_t z_handle_open(int32_t);
extern int64_t z_handle_field(void *);
extern int64_t z_handle_cmp(void *, void *);
extern uint64_t z_pass_string(void);
extern uint64_t z_bytes_literal(void);
extern uint64_t z_bytes_slice(void);
extern uint64_t z_bytes_array(void);
extern uint64_t z_bytes_null(void);
extern uint64_t z_bytes_from_ptr(uint8_t *, int64_t);
extern uint64_t z_export_bytes(const uint8_t *, int64_t);
extern int64_t z_cstr_roundtrip(const char *);
extern int64_t z_cstr_from_c(void);
extern int64_t z_cbytes_from_c(void);
extern int64_t z_cbytes_null(void);
extern int64_t z_call_export_cb(int64_t, void *);
extern int64_t z_callback_roundtrip(int64_t, void *);
extern int64_t z_indirect_param(CB, int64_t, void *);
extern int64_t z_void_callback(VoidCB);
extern int64_t z_apply_void(void);
extern int64_t z_call_void_cb(VoidCB);
extern int64_t z_cb(int64_t, void *);
extern int64_t z_cb_noargs(void);
extern float z_id_f32(float);
extern float z_apply_f32(F32CB, float);
extern float z_direct_f32(float);
extern double z_id_f32_f64(double);
extern double z_apply_f64(F64CB, double);
extern double z_direct_f64(double);
extern const char *z_greeting(void);
extern const char *z_echo_str(const char *);
extern int64_t z_many(int64_t, int64_t, int64_t, int64_t, int64_t, int64_t, int64_t, int64_t);
extern int64_t z_call_many(int64_t);
extern int64_t z_indirect_many(ManyCB, int64_t);

static float id32(float x) { return x; }
static double id64(double x) { return x; }

int main(void) {
    uint8_t arr[4] = {1, 0, 2, 3};
    uint8_t embedded[3] = {'a', 0, 'b'};
    uint64_t hashlit = fnv(embedded, 3);
    uint64_t hasha = fnv(arr, 4);

    if (z_handle_identity(&wins[1]) != &wins[1] || z_handle_identity(NULL) != NULL) return 1;
    if (z_null_handle() != NULL) return 2;
    if (z_handle_open(0) != 10 || z_handle_open(1) != 20) return 3;
    if (z_handle_cmp(&wins[0], &wins[0]) != 1 ||
        z_handle_cmp(&wins[0], &wins[1]) != 0 ||
        z_handle_cmp(NULL, NULL) != 1) return 4;
    if (z_handle_field(&wins[0]) != 107 || z_handle_field(&wins[1]) != 207) return 5;

    if (z_pass_string() != UINT64_MAX) return 6;
    if (z_bytes_literal() != hashlit || z_bytes_slice() != hashlit) return 7;
    if (z_bytes_array() != hasha) return 8;
    if (z_bytes_null() != UINT64_MAX) return 9;
    if (z_bytes_from_ptr(arr, 4) != hasha) return 10;
    if (z_export_bytes(arr, 4) != hasha + 77) return 11;
    if (z_export_bytes(NULL, 0) != 0) return 12;
    if (z_cstr_roundtrip(msg) != 42 || z_cstr_roundtrip(NULL) != -1) return 13;
    if (z_cstr_from_c() != 42) return 14;
    if (z_cbytes_from_c() != 42) return 15;
    if (z_cbytes_null() != 0) return 16;

    if (z_call_export_cb(5, &wins[0]) != 105) return 17;
    if (z_callback_roundtrip(3, &wins[1]) != 203 + 204) return 18;
    if (z_indirect_param(&z_cb, 6, &wins[0]) != 106) return 19;
    if (z_indirect_param((CB)0, 6, &wins[0]) != -1) return 20;
    if (z_void_callback(&z_cb_noargs) != 77 || z_apply_void() != 77) return 21;
    if (z_call_void_cb(&z_cb_noargs) != 77 || z_call_void_cb((VoidCB)0) != -1002) return 22;
    if (z_cb(9, &wins[1]) != 209) return 23;

    uint32_t bits32 = UINT32_C(0x7fc12345);
    float fv = f32(bits32);
    if (b32(z_id_f32(fv)) != bits32 || b32(z_apply_f32(id32, fv)) != bits32 ||
        b32(z_direct_f32(fv)) != bits32) return 24;
    uint64_t bits64 = UINT64_C(0x7ff8000000012345);
    double dv = f64(bits64);
    if (b64(z_id_f32_f64(dv)) != bits64 || b64(z_apply_f64(id64, dv)) != bits64 ||
        b64(z_direct_f64(dv)) != bits64) return 25;

    if (!str_eq(z_greeting(), "zincar")) return 26;
    if (!str_eq(z_echo_str(msg), msg) || z_echo_str(NULL) != NULL) return 27;
    if (z_many(1, 2, 3, 4, 5, 6, 7, 8) != 204) return 28;
    if (z_call_many(10) != 528 || z_indirect_many(&z_many, 10) != 528) return 29;
    if (z_indirect_many((ManyCB)0, 10) != -1) return 30;
    return 0;
}
