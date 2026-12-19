#include "ztr/translator.h"
#include <algorithm>
#include <map>

namespace ztr {

namespace {
struct HelperDef {
    const char* name;
    const char* body;
};
// Fixed order keeps emitted output independent of AST visitation details.
static const HelperDef kHelpers[] = {
    {"ztr_i8",  "fn ztr_i8(x: i64) i8 { return x; }\n"},
    {"ztr_i16", "fn ztr_i16(x: i64) i16 { return x; }\n"},
    {"ztr_i32", "fn ztr_i32(x: i64) i32 { return x; }\n"},
    {"ztr_i64", "fn ztr_i64(x: i64) i64 { return x; }\n"},
    {"ztr_u8",  "fn ztr_u8(x: i64) u8 { return x; }\n"},
    {"ztr_u16", "fn ztr_u16(x: i64) u16 { return x; }\n"},
    {"ztr_u32", "fn ztr_u32(x: i64) u32 { return x; }\n"},
    {"ztr_u64", "fn ztr_u64(x: i64) u64 { return x; }\n"},
    {"ztr_bool", "fn ztr_bool(x: i64) bool { return x != 0; }\n"},

    {"ztr_ushr64",
     "fn ztr_ushr64(a: i64, sh: i64) u64 {\n"
     "    if (sh == 0) { return a; }\n"
     "    let mask = (1 << (64 - sh)) - 1;\n"
     "    return (a >> sh) & mask;\n"
     "}\n"},
    {"ztr_udiv64",
     "fn ztr_udiv64(a: i64, b: i64) u64 {\n"
     "    let ub: u64 = b;\n"
     "    if (ub == 0) { panic(\"division by zero\"); }\n"
     "    let ua: u64 = a;\n"
     "    var q: u64 = 0;\n"
     "    var r: u64 = 0;\n"
     "    var i = 63;\n"
     "    while (i >= 0) {\n"
     "        let carry = (r >> 63) & 1;\n"
     "        let inbit = (ua >> i) & 1;\n"
     "        let ubit: u64 = inbit;\n"
     "        r = (r << 1) | ubit;\n"
     "        if (carry != 0 || r >= ub) {\n"
     "            r = r - ub;\n"
     "            let qbit: u64 = 1 << i;\n"
     "            q = q | qbit;\n"
     "        }\n"
     "        i = i - 1;\n"
     "    }\n"
     "    return q;\n"
     "}\n"},
    {"ztr_urem64",
     "fn ztr_urem64(a: i64, b: i64) u64 {\n"
     "    let ub: u64 = b;\n"
     "    if (ub == 0) { panic(\"division by zero\"); }\n"
     "    let ua: u64 = a;\n"
     "    var r: u64 = 0;\n"
     "    var i = 63;\n"
     "    while (i >= 0) {\n"
     "        let carry = (r >> 63) & 1;\n"
     "        let inbit = (ua >> i) & 1;\n"
     "        let ubit: u64 = inbit;\n"
     "        r = (r << 1) | ubit;\n"
     "        if (carry != 0 || r >= ub) { r = r - ub; }\n"
     "        i = i - 1;\n"
     "    }\n"
     "    return r;\n"
     "}\n"},

    {"ztr_rotl32",
     "fn ztr_rotl32(x: u32, r: i64) u32 {\n"
     "    if (r == 0) { return x; }\n"
     "    return (x << r) | (x >> (32 - r));\n"
     "}\n"},
    {"ztr_rotl64",
     "fn ztr_rotl64(x: u64, r: i64) u64 {\n"
     "    if (r == 0) { return x; }\n"
     "    let mask = (1 << (64 - r)) - 1;\n"
     "    let umask: u64 = mask;\n"
     "    return (x << r) | ((x >> r) & umask);\n"
     "}\n"},

    {"ztr_bswap32",
     "fn ztr_bswap32(x: u32) u32 {\n"
     "    let b0: u32 = x & 255;\n"
     "    let b1: u32 = (x >> 8) & 255;\n"
     "    let b2: u32 = (x >> 16) & 255;\n"
     "    let b3: u32 = (x >> 24) & 255;\n"
     "    return (b0 << 24) | (b1 << 16) | (b2 << 8) | b3;\n"
     "}\n"},
    {"ztr_bswap64",
     "fn ztr_bswap64(x: u64) u64 {\n"
     "    let b0: u64 = x & 255;\n"
     "    let b1: u64 = (x >> 8) & 255;\n"
     "    let b2: u64 = (x >> 16) & 255;\n"
     "    let b3: u64 = (x >> 24) & 255;\n"
     "    let b4: u64 = (x >> 32) & 255;\n"
     "    let b5: u64 = (x >> 40) & 255;\n"
     "    let b6: u64 = (x >> 48) & 255;\n"
     "    let b7: u64 = (x >> 56) & 255;\n"
     "    return (b0 << 56) | (b1 << 48) | (b2 << 40) | (b3 << 32) | (b4 << 24) | (b5 << 16) | (b6 << 8) | b7;\n"
     "}\n"},

    {"ztr_memcpy",
     "fn ztr_memcpy(dst: *u8, src: *u8, n: i64) *u8 {\n"
     "    var i = 0;\n"
     "    while (i < n) {\n"
     "        dst[i] = src[i];\n"
     "        i = i + 1;\n"
     "    }\n"
     "    return dst;\n"
     "}\n"},
    {"ztr_memset",
     "fn ztr_memset(dst: *u8, c: i64, n: i64) *u8 {\n"
     "    var i = 0;\n"
     "    while (i < n) {\n"
     "        dst[i] = c;\n"
     "        i = i + 1;\n"
     "    }\n"
     "    return dst;\n"
     "}\n"},
    {"ztr_memcmp",
     "fn ztr_memcmp(a: *u8, b: *u8, n: i64) i32 {\n"
     "    var i = 0;\n"
     "    while (i < n) {\n"
     "        let x = a[i];\n"
     "        let y = b[i];\n"
     "        if (x != y) { return x - y; }\n"
     "        i = i + 1;\n"
     "    }\n"
     "    return 0;\n"
     "}\n"},
};
} // namespace

std::string Translator::helperCall(const std::string& name) {
    useHelper(name);
    return "self::" + name;
}

void Translator::useHelper(const std::string& name) {
    usedHelpers.insert(name);
}

void Translator::emitPrelude(std::ostringstream& out) {
    if (usedHelpers.empty()) return;
    out << "// ---------------------------------------------------------------------------\n";
    out << "// C semantic helpers. Emitted only when the translation uses them.\n";
    out << "// ---------------------------------------------------------------------------\n\n";
    for (const auto& h : kHelpers) {
        if (usedHelpers.count(h.name)) {
            out << h.body << "\n";
        }
    }
}

} // namespace ztr
