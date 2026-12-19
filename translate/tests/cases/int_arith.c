#include <stdint.h>

int main(void) {
    uint32_t u = 0xffffffffu;
    if (u + 1u != 0u) return 1;
    if ((uint32_t)(u * 3u) != 0xfffffffdu) return 2;
    int32_t s = -7;
    if (s / 2 != -3) return 3;
    if (s % 2 != -1) return 4;
    if ((s >> 1) != -4) return 5;
    uint32_t sh = 0x80000000u;
    if ((sh >> 31) != 1u) return 6;
    if (((int8_t)0x80) != -128) return 7;
    uint8_t a = 200, b = 100;
    if ((int)a + (int)b != 300) return 8;
    if ((uint8_t)(a + b) != 44) return 9;
    int16_t n = -300;
    if ((uint16_t)n != 65236u) return 10;
    if ((int)(int64_t)-1 != -1) return 11;
    uint64_t big = 0xffffffffffffffffull;
    if (big + 1ull != 0ull) return 12;
    if ((big >> 1) != 0x7fffffffffffffffull) return 13;
    int64_t im = -9;
    if (im / 4 != -2 || im % 4 != -1) return 14;
    if ((im / 4) * 4 + (im % 4) != im) return 15;
    if (!(0x80000000u > 1u)) return 16;
    if (!((-1) < 1)) return 17;
    _Bool t = 3;
    if (t != 1) return 18;
    if ((_Bool)(-2) != 1) return 19;
    if (sizeof(uint32_t) != 4 || sizeof(int64_t) != 8) return 20;
    return 0;
}
