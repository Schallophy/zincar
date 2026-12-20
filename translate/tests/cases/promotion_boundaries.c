#include <stdint.h>
static int32_t s = -3;
static uint32_t u = 0x80000000u;
static int32_t vals(int32_t a, uint32_t b) { return a < b; }
int main(void) {
    uint8_t n = 250;
    unsigned v = (n += 10);
    if (v != 4 || n != 4) return 1;
    uint8_t r = 0;
    if ((r -= 1) != 255 || r != 255) return 2;
    if ((r *= 3) != 253 || r != 253) return 3;
    if ((r /= 2) != 126 || r != 126) return 4;
    int32_t k = s;
    if ((k /= 2u) != 2147483646 || k != 2147483646) return 5;
    if (vals(s, u) != 0 || (u >> 31) != 1u) return 6;
    if (((uint64_t)(int32_t)-2 / 3u) != 6148914691236517204ULL) return 7;
    if ((uint8_t)300 != 44 || (uint16_t)70000 != 4464) return 8;
    if ((_Bool)(uint64_t)0x8000000000000000ULL != 1 || (_Bool)0 != 0) return 9;
    return 0;
}
