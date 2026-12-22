#include <stddef.h>
#include <stdint.h>

typedef struct ErrBox { int32_t code; int64_t value; } *ErrBox;
static struct ErrBox box = { 12345, 678 };
static int32_t freed;
static uint8_t bytes4[4] = { 1, 2, 3, 4 };
static const char msg[] = "msg";

void c_out_i8(int8_t *p) { if (p) *p = INT8_MIN; }
void c_out_u8(uint8_t *p) { if (p) *p = UINT8_MAX - 5; }
void c_out_i16(int16_t *p) { if (p) *p = -30000; }
void c_out_u16(uint16_t *p) { if (p) *p = 60000; }
void c_out_i32(int32_t *p) { if (p) *p = -123456789; }
void c_out_u32(uint32_t *p) { if (p) *p = UINT32_C(3000000000); }
void c_out_i64(int64_t *p) { if (p) *p = INT64_C(-1234567890123); }
void c_out_u64(uint64_t *p) { if (p) *p = UINT64_C(15000000000000000000); }
void c_out_pair(uint32_t *p) { if (p) { p[0] = 100; p[1] = 200; } }

void c_fill(uint8_t *p, int64_t n, int32_t seed) {
    if (!p) return;
    for (int64_t i = 0; i < n; i++) p[i] = (uint8_t)(seed + i);
}
int64_t c_sum_bytes(const uint8_t *p, int64_t n) {
    if (!p) return -1;
    int64_t s = 0;
    for (int64_t i = 0; i < n; i++) s += p[i];
    return s;
}

int32_t c_err_try(ErrBox *out_err, int32_t fail) {
    if (!out_err) return 0;
    if (fail) { *out_err = NULL; return -1; }
    *out_err = &box;
    return 0;
}
int32_t c_err_replace(ErrBox *out_err, ErrBox value) {
    if (!out_err) return -1;
    *out_err = value;
    return 0;
}
ErrBox c_err_peek(void) { return &box; }
int64_t c_err_value(ErrBox value) { return value ? value->value : -1; }
void c_err_free(ErrBox value) { if (value) freed++; }
int64_t c_err_freed(void) { return freed; }

int32_t c_out_bytes(uint8_t **out_p, int32_t which) {
    if (!out_p) return -1;
    *out_p = which ? bytes4 : NULL;
    return 0;
}
int32_t c_out_str(const char **out_s, int32_t which) {
    if (!out_s) return -1;
    *out_s = which ? msg : NULL;
    return 0;
}
static int64_t cb100(int64_t x) { return x + 100; }
int32_t c_out_fp(int64_t (**out_f)(int64_t), int32_t which) {
    if (!out_f) return -1;
    *out_f = which ? cb100 : NULL;
    return 0;
}
int64_t c_call_fp(int64_t (*f)(int64_t), int64_t x) { return f ? f(x) : -999; }
int64_t c_check_msg(const char *s) {
    if (!s) return 0;
    int64_t i = 0;
    while (s[i] && s[i] == msg[i]) i++;
    return s[i] == msg[i] ? 42 : 0;
}
const char *c_get_msg(void) { return msg; }

int64_t c_sources(int64_t count, const char *const *srcs, int64_t *lens) {
    if (count < 0) return -1;
    if (count == 0) return 0;
    if (!srcs) return -1;
    int64_t total = 0;
    for (int64_t i = 0; i < count; i++) {
        if (!srcs[i]) return -1;
        int64_t n = 0;
        while (srcs[i][n]) n++;
        if (lens && lens[i] != n) return -2;
        total += n;
    }
    return total;
}

extern int64_t z_out_i8(void);
extern uint64_t z_out_u8(void);
extern int64_t z_out_i16(void);
extern uint64_t z_out_u16(void);
extern int64_t z_out_i32(void);
extern uint64_t z_out_u32(void);
extern int64_t z_out_i64(void);
extern uint64_t z_out_u64(void);
extern int64_t z_out_array(void);
extern int64_t z_call_export_out(void);
extern int64_t z_fill_array(void);
extern int64_t z_fill_view(void);
extern int64_t z_fill_ptr(void);
extern int64_t z_fill_null(void);
extern int64_t z_write_buf(uint8_t *, int64_t);
extern int64_t z_forward_buf(uint8_t *, int64_t);
extern int64_t z_out_err(int32_t);
extern int64_t z_out_err_forward(int32_t);
extern int64_t z_out_optional(void);
extern int64_t z_out_bytes(int32_t);
extern int64_t z_out_str(int32_t);
extern int64_t z_out_fp(int32_t, int64_t);
extern int32_t z_make_err(ErrBox *, int32_t);
extern int32_t z_forward_out(ErrBox *, int32_t);
extern int64_t z_sources_values(void);
extern int64_t z_sources_one(void);
extern int64_t z_sources_cstr(void);
extern int64_t z_sources_null(void);
extern int64_t z_check_sources(int64_t, const char *const *);
extern int64_t z_forward_sources(int64_t, const char *const *, int64_t *);

int main(void) {
    if (z_out_i8() != INT8_MIN) return 1;
    if (z_out_u8() != UINT8_MAX - 5) return 2;
    if (z_out_i16() != -30000) return 3;
    if (z_out_u16() != 60000) return 4;
    if (z_out_i32() != -123456789) return 5;
    if (z_out_u32() != UINT32_C(3000000000)) return 6;
    if (z_out_i64() != INT64_C(-1234567890123)) return 7;
    if (z_out_u64() != UINT64_C(15000000000000000000)) return 8;
    if (z_out_array() != 300) return 9;
    if (z_call_export_out() != -77) return 10;

    if (z_fill_array() != 14320) return 11;
    if (z_fill_view() != 25430) return 12;
    if (z_fill_ptr() != 36540) return 13;
    if (z_fill_null() != 1) return 14;
    uint8_t buf[4] = { 0, 0, 0, 0 };
    if (z_write_buf(buf, 4) != 4) return 15;
    if (buf[0] != 'A' || buf[1] != 'B' || buf[2] != 'C' || buf[3] != 'D') return 16;
    buf[0] = buf[1] = buf[2] = buf[3] = 0;
    if (z_forward_buf(buf, 4) != 65 + 66 + 67 + 68) return 17;
    if (buf[3] != 'D') return 18;

    if (z_out_err(1) != -1) return 19;
    if (z_out_err(0) != 678) return 20;
    if (z_out_err_forward(0) != 678) return 21;
    if (z_out_err_forward(1) != -1) return 22;
    if (c_err_freed() != 2) return 23;
    if (z_out_optional() != 1) return 24;
    if (z_out_bytes(1) != 10) return 25;
    if (z_out_bytes(0) != -2) return 26;
    if (z_out_str(1) != 42) return 27;
    if (z_out_str(0) != -2) return 28;
    if (z_out_fp(1, 5) != 105) return 29;
    if (z_out_fp(0, 5) != -2) return 30;

    ErrBox err = &box;
    if (z_make_err(&err, 0) != 0 || err != &box || c_err_value(err) != 678) return 31;
    if (z_make_err(&err, 1) != -2 || err != NULL) return 32;
    if (z_make_err(NULL, 0) != -1) return 33;
    err = &box;
    if (z_forward_out(&err, 0) != 0 || err != &box) return 34;
    if (z_forward_out(&err, 1) != -1 || err != NULL) return 35;

    if (z_sources_values() != 9) return 36;
    if (z_sources_one() != 4) return 37;
    if (z_sources_cstr() != 3) return 38;
    if (z_sources_null() != 0) return 39;
    const char *names[2] = { "alpha", "beta" };
    const char *src_one = msg;
    int64_t lens[2] = { 5, 4 };
    if (z_check_sources(1, &src_one) != 42) return 40;
    if (z_check_sources(0, &src_one) != -1) return 41;
    if (z_check_sources(1, NULL) != -1) return 42;
    if (z_forward_sources(2, names, lens) != 9) return 43;
    if (z_forward_sources(0, NULL, NULL) != 0) return 44;
    return 0;
}
