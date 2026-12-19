#include <stdint.h>

static uint8_t first_byte(const char *s) {
    return (uint8_t)s[0];
}

int main(void) {
    const char *a = "A\xff\n";
    if (first_byte(a) != 0x41) return 1;
    if ((uint8_t)a[1] != 0xff) return 2;
    if ((uint8_t)a[2] != 0x0a) return 3;
    if (a[3] != 0) return 4;
    const char *b = "quote\"slash\\";
    if (b[5] != '"') return 5;
    if (b[11] != '\\') return 6;
    return 0;
}
