#include <stdint.h>

int64_t c_fn_symbol(int32_t x) { return (int64_t)x * 3 + 7; }
int64_t c_call_fnptr(int64_t (*fn)(int32_t), int32_t x) { return fn(x); }

extern int64_t z_fncast_call(int32_t);
extern int64_t z_fncast_forward(int32_t);
extern int64_t z_fncast_null(void);
extern uint64_t z_fncast_libc(void);

int main(void) {
    if (z_fncast_call(11) != 40) { return 1; }
    if (z_fncast_forward(-5) != -8) { return 2; }
    if (z_fncast_null() != 1) { return 3; }
    if (z_fncast_libc() != 6) { return 4; }
    return 0;
}
