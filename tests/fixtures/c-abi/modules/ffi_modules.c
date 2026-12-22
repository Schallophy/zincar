#include <stdint.h>

typedef int64_t (*ModCb)(int64_t, int64_t);
static ModCb saved;
static int64_t freed;

int64_t c_mod_add(int64_t a, int64_t b) { return a + b; }
void c_mod_register(ModCb cb) { saved = cb; }
int64_t c_mod_invoke(int64_t v) { return saved ? saved(v, 10) : -1; }

extern int64_t modules_value(int64_t);
extern int64_t modules_direct(int64_t);
extern int64_t modules_invoke(int64_t);
extern int64_t modules_forward(int64_t);
extern int64_t module_callback(int64_t, int64_t);

int main(void) {
    if (modules_value(3) != 39) return 1;
    if (modules_direct(4) != 9) return 2;
    if (modules_invoke(5) != 15) return 3;
    if (modules_forward(5) != 8) return 4;
    if (module_callback(2, 4) != 6) return 5;
    if (saved == 0 || saved(1, 2) != 3) return 6;
    (void)freed;
    return 0;
}
