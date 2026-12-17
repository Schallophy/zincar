#ifndef ZINCAR_JIT_WINDOWS_ARM64_H
#define ZINCAR_JIT_WINDOWS_ARM64_H

/* Only the classic ARM64, all-RVA image profile of our static emitter and
 * linker. Not a general-purpose PE loader, nor a security sandbox. */
#include <stdint.h>
#include <stddef.h>
#include <string.h>

enum { ARM64_JIT_PAGE = 4096, ARM64_JIT_CAP = 16 * 1024 * 1024 };

typedef struct { uint32_t rva, size, raw, rawsize; } arm64_jit_region;
typedef struct {
    arm64_jit_region text, ro, data, pdata;
    uint32_t headers, image, entry, unwind_count;
    uint32_t imports, import_size, iat, iat_size, stack;
} arm64_jit_image;

static uint32_t arm64_jit_get(const uint8_t *p, unsigned n) {
    uint32_t r = 0;
    for (unsigned i = 0; i < n; ++i) r |= (uint32_t)p[i] << (i * 8);
    return r;
}

static int arm64_jit_range(uint32_t start, uint32_t size, uint32_t lo, uint32_t len) {
    return start >= lo && start - lo <= len && size <= len - (start - lo);
}

static int arm64_jit_contains(arm64_jit_region r, uint32_t site, uint32_t len) {
    return arm64_jit_range(site, len, r.rva, r.size);
}

static const uint8_t *arm64_jit_at(const uint8_t *file, arm64_jit_region r, uint32_t p) {
    return file + r.raw + (p - r.rva);
}

static int arm64_jit_inspect(const uint8_t *file, size_t size, arm64_jit_image *im) {
    memset(im, 0, sizeof *im);
    if (size < 512 || size > ARM64_JIT_CAP || memcmp(file, "MZ", 2)) return 0;
    uint32_t pe = arm64_jit_get(file + 60, 4);
    if (pe < 64 || !arm64_jit_range(pe, 24, 0, (uint32_t)size) ||
        memcmp(file + pe, "PE\0\0", 4) || arm64_jit_get(file + pe + 4, 2) != 0xaa64 ||
        arm64_jit_get(file + pe + 12, 4) || arm64_jit_get(file + pe + 16, 4) ||
        arm64_jit_get(file + pe + 20, 2) != 240 || arm64_jit_get(file + pe + 22, 2) != 0x22) return 0;

    uint32_t count = arm64_jit_get(file + pe + 6, 2), sec = pe + 24 + 240;
    if ((count != 3 && count != 4) || !arm64_jit_range(pe, 24 + 240 + count * 40, 0, (uint32_t)size)) return 0;
    const uint8_t *o = file + pe + 24;
    im->headers = arm64_jit_get(o + 60, 4);
    im->image = arm64_jit_get(o + 56, 4);
    im->entry = arm64_jit_get(o + 16, 4);
    im->stack = arm64_jit_get(o + 72, 4);
    if (arm64_jit_get(o, 2) != 0x20b || arm64_jit_get(o + 32, 4) != ARM64_JIT_PAGE ||
        arm64_jit_get(o + 36, 4) != 512 || arm64_jit_get(o + 68, 2) != 3 ||
        arm64_jit_get(o + 76, 4) || im->stack < 1024U * 1024U || im->stack > 1024U * 1024U * 1024U ||
        im->stack % ARM64_JIT_PAGE || arm64_jit_get(o + 108, 4) != 16 ||
        im->headers > ARM64_JIT_PAGE || im->headers % 512 || im->headers < sec + count * 40 ||
        im->image > ARM64_JIT_CAP) return 0;

    uint32_t rva = ARM64_JIT_PAGE, raw = im->headers;
    for (uint32_t i = 0; i < count; ++i) {
        const uint8_t *s = file + sec + i * 40;
        int writable = count == 4 && i == 2;
        const char *name = i == 0 ? ".text\0\0" : i == 1 ? ".rdata\0" :
                           writable ? ".data\0\0" : ".pdata\0";
        uint32_t flags = i == 0 ? 0x60000020 : writable ? 0xc0000040 : 0x40000040;
        arm64_jit_region *dest = i == 0 ? &im->text : i == 1 ? &im->ro :
                                 writable ? &im->data : &im->pdata;
        uint32_t bytes = arm64_jit_get(s + 8, 4), disk = arm64_jit_get(s + 16, 4);
        if (memcmp(s, name, 8) || !bytes || bytes > ARM64_JIT_CAP ||
            arm64_jit_get(s + 12, 4) != rva || disk != (bytes + 511) / 512 * 512 ||
            arm64_jit_get(s + 20, 4) != raw || arm64_jit_get(s + 24, 4) ||
            arm64_jit_get(s + 28, 4) || arm64_jit_get(s + 32, 4) ||
            arm64_jit_get(s + 36, 4) != flags ||
            !arm64_jit_range(raw, disk, 0, (uint32_t)size)) return 0;
        *dest = (arm64_jit_region){ rva, bytes, raw, disk };
        rva += (bytes + ARM64_JIT_PAGE - 1) / ARM64_JIT_PAGE * ARM64_JIT_PAGE;
        raw += disk;
    }
    if (rva != im->image || raw != size || im->entry % 4 ||
        !arm64_jit_contains(im->text, im->entry, 4)) return 0;

    for (unsigned i = 0; i < 16; ++i) {
        uint32_t p = arm64_jit_get(o + 112 + i * 8, 4);
        uint32_t n = arm64_jit_get(o + 116 + i * 8, 4);
        if (i == 3) {
            if (p != im->pdata.rva || n != im->pdata.size || !n || n % 8) return 0;
            im->unwind_count = n / 8;
        } else if (i == 1 || i == 12 || i == 6) {
            if (i == 6 && !p && !n) continue;
            if (!n || !arm64_jit_contains(im->ro, p, n)) return 0;
            if (i == 1) { im->imports = p; im->import_size = n; }
            if (i == 12) { im->iat = p; im->iat_size = n; }
        } else if (p || n) {
            /* Reject all base relocations, TLS etc. ADRP/branches and unwind
             * RVAs stay valid when the entire page-aligned image moves. */
            return 0;
        }
    }

    uint32_t previous = im->text.rva;
    int entry_seen = 0;
    for (uint32_t i = 0; i < im->unwind_count; ++i) {
        const uint8_t *p = file + im->pdata.raw + i * 8;
        uint32_t begin = arm64_jit_get(p, 4), info = arm64_jit_get(p + 4, 4);
        if (begin < previous || begin % 4) return 0;
        if (info % 4 || !arm64_jit_contains(im->ro, info, 4)) return 0;
        /* Our compiler emits full v0 xdata without exception handlers.
         * Validate its encoded extent, including extended count forms. */
        const uint8_t *x = arm64_jit_at(file, im->ro, info);
        uint32_t h = arm64_jit_get(x, 4), bytes = 4;
        uint32_t length = (h & 0x3ffff) * 4, epilogs = (h >> 22) & 31, words = h >> 27;
        if ((h & 0x1c0000) || !length || !arm64_jit_contains(im->text, begin, length)) return 0;
        if (!words && !epilogs) {
            if (!arm64_jit_contains(im->ro, info, 8)) return 0;
            uint32_t extended = arm64_jit_get(x + 4, 4);
            if (extended >> 24) return 0;
            epilogs = extended & 0xffff;
            words = (extended >> 16) & 0xff;
            bytes += 4;
        }
        if (!words || !arm64_jit_contains(im->ro, info, bytes + 4 * words +
                                         ((h & (1U << 21)) ? 0 : 4 * epilogs))) return 0;
        if (begin == im->entry) entry_seen = 1;
        previous = begin + length;
    }
    return entry_seen;
}

#endif
