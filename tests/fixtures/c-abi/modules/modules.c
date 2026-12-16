#include <stdint.h>
extern int64_t value(void);
extern int64_t left_value(void);
extern int64_t right_value(void);
int main(void) {
    if (left_value() != 7) return 1;
    if (right_value() != 35) return 2;
    if (value() != 42) return 3;
    return 0;
}
