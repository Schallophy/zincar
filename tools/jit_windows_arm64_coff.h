#ifndef ZINCAR_JIT_WINDOWS_ARM64_COFF_H
#define ZINCAR_JIT_WINDOWS_ARM64_COFF_H

/* Link only the ARM64 COFF shape produced by Zincar's formal AOT backend
 * and clang's integrated assembler. Output is a private PE image in memory. */
#include <stdlib.h>
#include "jit_windows_arm64.h"

enum { C_TEXT, C_DATA, C_BSS, C_XDATA, C_PDATA, C_SECTIONS };
typedef struct { uint32_t size, raw, rel, count, rva, kind; } arm_coff_sec;
typedef struct { const uint8_t *name; uint32_t len, value; int32_t sec; uint8_t storage; } arm_coff_sym;
typedef struct { const char *name; uint32_t hint, iat; uint8_t group, used; } arm_coff_import;

static void arm_put(uint8_t *p, uint32_t v, unsigned len) {
    for (unsigned i = 0; i < len; ++i) p[i] = (uint8_t)(v >> (i * 8));
}

static uint32_t arm_align(uint32_t n, uint32_t by) { return (n + by - 1) & ~(by - 1); }

static int arm_name(arm_coff_sym s, const char *p) {
    return strlen(p) == s.len && !memcmp(s.name, p, s.len);
}

static arm_coff_import *arm_import(arm_coff_sym s, arm_coff_import *table, size_t n) {
    if (s.sec || s.value || s.storage != 2 || s.len < 6 || memcmp(s.name, "__imp_", 6)) return NULL;
    s.name += 6;
    s.len -= 6;
    for (size_t i = 0; i < n; ++i) if (arm_name(s, table[i].name)) return &table[i];
    return NULL;
}

static uint32_t arm_ro(uint8_t *ro, uint32_t *cursor, const void *data, uint32_t n,
                       uint32_t alignment, uint32_t base) {
    uint32_t start = arm_align(*cursor, alignment);
    if (!arm64_jit_range(start, n, 0, ARM64_JIT_CAP)) return 0;
    *cursor = start + n;
    if (data) memcpy(ro + start, data, n);
    else memset(ro + start, 0, n);
    return base + start;
}

static int arm_entries_compare(const void *a, const void *b) {
    uint32_t x = arm64_jit_get(a, 4), y = arm64_jit_get(b, 4);
    return (x > y) - (x < y);
}

static uint8_t *arm_link_coff(const uint8_t *obj, size_t size, size_t *out_size) {
    arm_coff_sec sec[C_SECTIONS] = {{0}};
    arm_coff_sym *symbols = NULL;
    uint8_t *ro = NULL, *pe = NULL, *result = NULL;
    uint8_t seen = 0;
    static const char kinds[C_SECTIONS][8] = {".text", ".data", ".bss", ".xdata", ".pdata"};
    arm_coff_import imports[] = {
        {"CloseHandle",0,0,0,0}, {"CreateFileW",0,0,0,0}, {"ExitProcess",0,0,0,0},
        {"GetCommandLineW",0,0,0,0}, {"GetLastError",0,0,0,0}, {"GetStdHandle",0,0,0,0},
        {"LocalFree",0,0,0,0}, {"MultiByteToWideChar",0,0,0,0}, {"ReadFile",0,0,0,0},
        {"Sleep",0,0,0,0}, {"VirtualAlloc",0,0,0,0}, {"VirtualFree",0,0,0,0},
        {"WideCharToMultiByte",0,0,0,0}, {"WriteFile",0,0,0,0},
        {"CommandLineToArgvW",0,0,1,0},
    };
    size_t import_n = sizeof imports / sizeof *imports;
    if (size < 20 + 40 * C_SECTIONS || size > ARM64_JIT_CAP ||
        arm64_jit_get(obj, 2) != 0xaa64 || arm64_jit_get(obj + 2, 2) != C_SECTIONS ||
        arm64_jit_get(obj + 16, 4)) goto done;
    for (unsigned i = 0; i < C_SECTIONS; ++i) {
        const uint8_t *p = obj + 20 + 40 * i;
        unsigned k = 0;
        while (k < C_SECTIONS && memcmp(p, kinds[k], 8)) ++k;
        if (k == C_SECTIONS || (seen & (1U << k)) || arm64_jit_get(p + 8, 4) ||
            arm64_jit_get(p + 12, 4) || arm64_jit_get(p + 28, 4) ||
            arm64_jit_get(p + 34, 2) || (arm64_jit_get(p + 36, 4) & 0x01000000)) goto done;
        seen |= 1U << k;
        sec[i] = (arm_coff_sec){arm64_jit_get(p + 16, 4), arm64_jit_get(p + 20, 4),
                               arm64_jit_get(p + 24, 4), arm64_jit_get(p + 32, 2), 0, k};
        if (!arm64_jit_range(sec[i].raw, sec[i].size, 0, (uint32_t)size) ||
            !arm64_jit_range(sec[i].rel, sec[i].count * 10, 0, (uint32_t)size) ||
            (k == C_BSS && (sec[i].size || sec[i].count))) goto done;
    }
    uint32_t by_kind[C_SECTIONS];
    for (unsigned i = 0; i < C_SECTIONS; ++i) by_kind[sec[i].kind] = i;
    arm_coff_sec *text = sec + by_kind[C_TEXT], *data = sec + by_kind[C_DATA];
    arm_coff_sec *xdata = sec + by_kind[C_XDATA], *pdata = sec + by_kind[C_PDATA];
    if (!text->size || !xdata->size || !pdata->size || pdata->size % 8) goto done;
    uint32_t sym_at = arm64_jit_get(obj + 8, 4), nsyms = arm64_jit_get(obj + 12, 4);
    if (sym_at < 20 + 40 * C_SECTIONS || nsyms >= ARM64_JIT_CAP / 18 ||
        !arm64_jit_range(sym_at, nsyms * 18 + 4, 0, (uint32_t)size)) goto done;
    uint32_t str_at = sym_at + nsyms * 18, str_size = arm64_jit_get(obj + str_at, 4);
    if (str_size < 4 || str_size != size - str_at) goto done;
    symbols = calloc(nsyms, sizeof *symbols);
    ro = calloc(ARM64_JIT_CAP, 1);
    if (!symbols || !ro) goto done;
    for (uint32_t i = 0; i < nsyms;) {
        const uint8_t *s = obj + sym_at + i * 18, *name = s;
        uint32_t len, limit = 8;
        if (!arm64_jit_get(s, 4)) {
            uint32_t off = arm64_jit_get(s + 4, 4);
            if (off < 4 || off >= str_size) goto done;
            name = obj + str_at + off;
            limit = str_size - off;
            if (!memchr(name, 0, limit)) goto done;
        }
        for (len = 0; len < limit && name[len]; ++len) {}
        uint32_t section = arm64_jit_get(s + 12, 2);
        symbols[i] = (arm_coff_sym){name, len, arm64_jit_get(s + 8, 4),
                                    section < 32768 ? (int32_t)section : (int32_t)section - 65536, s[16]};
        if (s[17] >= nsyms - i) goto done;
        i += 1U + s[17];
    }
    for (unsigned i = 0; i < C_SECTIONS; ++i) {
        for (uint32_t j = 0; j < sec[i].count; ++j) {
            uint32_t index = arm64_jit_get(obj + sec[i].rel + j * 10 + 4, 4);
            if (index >= nsyms || !symbols[index].name) goto done;
            if (!symbols[index].sec) {
                arm_coff_import *imp = arm_import(symbols[index], imports, import_n);
                if (!imp) goto done;
                imp->used = 1;
            }
        }
    }
    text->rva = ARM64_JIT_PAGE;
    xdata->rva = arm_align(text->rva + text->size, ARM64_JIT_PAGE);
    uint32_t rlen = xdata->size;
    memcpy(ro, obj + xdata->raw, rlen);
    static const char *const dll[] = {"KERNEL32.dll", "SHELL32.dll"};
    uint32_t used[2] = {0}, ilt[2] = {0}, dll_rva[2] = {0};
    for (size_t i = 0; i < import_n; ++i) if (imports[i].used) ++used[imports[i].group];
    uint32_t desc_size = 20 * (1U + !!used[0] + !!used[1]);
    if (!used[0]) goto done;
    uint32_t desc = arm_ro(ro, &rlen, NULL, desc_size, 4, xdata->rva);
    if (!desc) goto done;
    for (unsigned g = 0; g < 2; ++g) if (used[g]) {
        dll_rva[g] = arm_ro(ro, &rlen, dll[g], (uint32_t)strlen(dll[g]) + 1, 1, xdata->rva);
        if (!dll_rva[g]) goto done;
        for (size_t i = 0; i < import_n; ++i) if (imports[i].used && imports[i].group == g) {
            unsigned n = (unsigned)strlen(imports[i].name);
            imports[i].hint = arm_ro(ro, &rlen, NULL, n + 3, 2, xdata->rva);
            if (!imports[i].hint) goto done;
            memcpy(ro + imports[i].hint - xdata->rva + 2, imports[i].name, n);
        }
        ilt[g] = arm_ro(ro, &rlen, NULL, 8 * (used[g] + 1), 8, xdata->rva);
        if (!ilt[g]) goto done;
        uint32_t cursor = ilt[g] - xdata->rva;
        for (size_t i = 0; i < import_n; ++i) if (imports[i].used && imports[i].group == g) {
            arm_put(ro + cursor, imports[i].hint, 4);
            cursor += 8;
        }
    }
    uint32_t iat = 0;
    for (unsigned g = 0; g < 2; ++g) if (used[g]) {
        uint32_t slot = arm_ro(ro, &rlen, ro + ilt[g] - xdata->rva, 8 * (used[g] + 1), 8, xdata->rva);
        if (!slot) goto done;
        if (!iat) iat = slot;
        uint8_t *d = ro + desc - xdata->rva + 20 * g;
        arm_put(d, ilt[g], 4); arm_put(d + 12, dll_rva[g], 4); arm_put(d + 16, slot, 4);
        for (size_t i = 0; i < import_n; ++i) if (imports[i].used && imports[i].group == g) {
            imports[i].iat = slot;
            slot += 8;
        }
    }
    data->rva = arm_align(xdata->rva + rlen, ARM64_JIT_PAGE);
    pdata->rva = arm_align(data->rva + data->size, ARM64_JIT_PAGE);
    uint32_t image_size = arm_align(pdata->rva + pdata->size, ARM64_JIT_PAGE);
    uint32_t disk[C_SECTIONS] = {512, 0, 0, 0, 0};
    disk[C_XDATA] = disk[C_TEXT] + arm_align(text->size, 512);
    disk[C_DATA] = disk[C_XDATA] + arm_align(rlen, 512);
    disk[C_PDATA] = disk[C_DATA] + arm_align(data->size, 512);
    uint32_t file_size = disk[C_PDATA] + arm_align(pdata->size, 512);
    if (image_size > ARM64_JIT_CAP || file_size >= ARM64_JIT_CAP) goto done;
    pe = calloc(file_size, 1);
    if (!pe) goto done;
    for (unsigned i = 0; i < C_SECTIONS; ++i) {
        arm_coff_sec s = sec[i];
        unsigned k = s.kind;
        if (k == C_BSS) continue;
        uint8_t *buf = pe + disk[k];
        memcpy(buf, k == C_XDATA ? ro : obj + s.raw, k == C_XDATA ? rlen : s.size);
        for (uint32_t j = 0; j < s.count; ++j) {
            const uint8_t *r = obj + s.rel + j * 10;
            uint32_t loc = arm64_jit_get(r, 4), kind = arm64_jit_get(r + 8, 2), address;
            arm_coff_sym sym = symbols[arm64_jit_get(r + 4, 4)];
            if (loc % 4 || !arm64_jit_range(loc, 4, 0, s.size)) goto done;
            if (!sym.sec) {
                arm_coff_import *imp = arm_import(sym, imports, import_n);
                if (!imp || !imp->iat) goto done;
                address = imp->iat;
            } else {
                if (sym.sec < 1 || sym.sec > C_SECTIONS) goto done;
                arm_coff_sec to = sec[sym.sec - 1];
                if (to.kind == C_BSS || sym.value > to.size) goto done;
                address = to.rva + sym.value;
            }
            uint32_t op = arm64_jit_get(buf + loc, 4);
            if (k == C_PDATA && kind == 2 && op <= UINT32_MAX - address) {
                op += address;
            } else if (k == C_TEXT && kind == 4 && (op & 0x9fffffe0) == 0x90000000) {
                uint32_t delta = (address >> 12) - ((s.rva + loc) >> 12);
                op |= ((delta & 3) << 29) | (((delta >> 2) & 0x7ffff) << 5);
            } else if (k == C_TEXT && kind == 6 && (op & 0xfffffc00) == 0x91000000) {
                op |= (address & 4095) << 10;
            } else if (k == C_TEXT && kind == 7 && (op & 0xfffffc00) == 0xf9400000 && address % 8 == 0) {
                op |= ((address & 4095) >> 3) << 10;
            } else goto done;
            arm_put(buf + loc, op, 4);
        }
    }
    uint32_t entry = 0;
    for (uint32_t i = 0; i < nsyms; ++i) if (symbols[i].name &&
            arm_name(symbols[i], "zcr_windows_start") && symbols[i].sec == (int32_t)by_kind[C_TEXT] + 1) {
        if (entry || symbols[i].value >= text->size) goto done;
        entry = text->rva + symbols[i].value;
    }
    if (!entry) goto done;
    qsort(pe + disk[C_PDATA], pdata->size / 8, 8, arm_entries_compare);
    memcpy(pe, "MZ", 2); arm_put(pe + 60, 64, 4); memcpy(pe + 64, "PE\0\0", 4);
    unsigned count = 3 + !!data->size;
    arm_put(pe + 68, 0xaa64, 2); arm_put(pe + 70, count, 2);
    arm_put(pe + 84, 240, 2); arm_put(pe + 86, 0x22, 2);
    uint8_t *o = pe + 88;
    arm_put(o, 0x20b, 2); arm_put(o + 16, entry, 4); arm_put(o + 20, text->rva, 4);
    arm_put(o + 24, 0x40000000, 4); arm_put(o + 28, 1, 4);
    arm_put(o + 32, ARM64_JIT_PAGE, 4); arm_put(o + 36, 512, 4);
    arm_put(o + 56, image_size, 4); arm_put(o + 60, 512, 4); arm_put(o + 68, 3, 2);
    arm_put(o + 70, 0x8160, 2); arm_put(o + 72, 32U * 1024 * 1024, 4);
    arm_put(o + 80, 65536, 4); arm_put(o + 88, 1024U * 1024, 4); arm_put(o + 96, 4096, 4);
    arm_put(o + 108, 16, 4); arm_put(o + 120, desc, 4); arm_put(o + 124, desc_size, 4);
    arm_put(o + 136, pdata->rva, 4); arm_put(o + 140, pdata->size, 4);
    arm_put(o + 208, iat, 4); arm_put(o + 212, xdata->rva + rlen - iat, 4);
    unsigned order[] = {C_TEXT, C_XDATA, C_DATA, C_PDATA};
    for (unsigned i = 0, j = 0; i < 4; ++i) {
        unsigned k = order[i];
        arm_coff_sec s = sec[by_kind[k]];
        if (k == C_DATA && !s.size) continue;
        uint32_t len = k == C_XDATA ? rlen : s.size;
        uint8_t *h = o + 240 + 40 * j++;
        memcpy(h, k == C_XDATA ? ".rdata\0" : kinds[k], 8);
        arm_put(h + 8, len, 4); arm_put(h + 12, s.rva, 4);
        arm_put(h + 16, arm_align(len, 512), 4); arm_put(h + 20, disk[k], 4);
        arm_put(h + 36, k == C_TEXT ? 0x60000020 : k == C_DATA ? 0xc0000040 : 0x40000040, 4);
    }
    arm64_jit_image profile;
    if (!arm64_jit_inspect(pe, file_size, &profile)) goto done;
    *out_size = file_size;
    result = pe;
    pe = NULL;
done:
    free(symbols);
    free(ro);
    free(pe);
    return result;
}

#endif
