#include <stdint.h>
#include <string.h>

int main(void) {
    uint8_t src[8] = {1, 2, 3, 4, 250, 251, 252, 253};
    uint32_t v = 0;
    memcpy(&v, src, 4);
    if (v != 0x04030201u) return 1;
    uint64_t w = 0;
    memcpy(&w, src + 1, 4);
    if ((uint32_t)w != 0xfa040302u) return 2;
    uint8_t dst[8];
    memset(dst, 0, 8);
    if (dst[0] != 0 || dst[7] != 0) return 3;
    memcpy(dst + 1, src, 4);
    if (memcmp(dst + 1, src, 4) != 0) return 4;
    if (memcmp(dst, src, 4) == 0) return 5;
    memset(dst + 2, 0xff, 3);
    if (dst[2] != 0xff || dst[4] != 0xff || dst[5] != 0) return 6;
    /* Address materialization accounting: the same local is a small-memcpy
       destination and later a source taking its address. */
    uint32_t t = 0;
    memcpy(&t, src, 4);
    uint8_t copyback[4];
    memcpy(copyback, &t, 4);
    if (copyback[0] != 1 || copyback[1] != 2 || copyback[2] != 3 || copyback[3] != 4) return 7;
    return 0;
}
