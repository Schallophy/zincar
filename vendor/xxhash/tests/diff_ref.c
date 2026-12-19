#include <stdio.h>
#include <stdint.h>
#include "xxhash.h"
static uint32_t st = 0x12345678u;
static uint8_t nextb(void) {
    st = st * 1103515245u + 12345u;
    return (uint8_t)((st >> 16) & 0xffu);
}
int main(void) {
    static uint8_t buf[65544];
    for (int i = 0; i < 65544; i++) buf[i] = nextb();
    unsigned lens[] = {0,1,2,3,4,5,7,8,15,16,17,31,32,33,63,64,65,127,128,255,256,1000,4096,65536};
    uint32_t seeds32[] = {0u, 1u, 2654435761u, 123456789u};
    uint64_t seeds64[] = {0ull, 1ull, 2654435761ull, 1234567890123456789ull};
    for (unsigned li = 0; li < sizeof(lens)/sizeof(lens[0]); li++) {
        unsigned len = lens[li];
        for (unsigned off = 0; off < 8; off++) {
            for (unsigned si = 0; si < 4; si++) {
                uint32_t h32 = XXH32(buf + off, len, seeds32[si]);
                uint64_t h64 = XXH64(buf + off, len, seeds64[si]);
                printf("%u %u %u %u %u %u\n", len, off, si,
                       (unsigned)h32, (unsigned)(h64 >> 32), (unsigned)(h64 & 0xffffffffu));
            }
        }
    }
    return 0;
}
