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
// These are ordinary module functions with natural names; the translator
// reserves those names when assigning C declaration/field/local identifiers.
static const HelperDef kHelpers[] = {
    {"rotl32",
     "fn rotl32(x: u32, r: i64) u32 {\n"
     "    let n = r & 31;\n"
     "    if (n == 0) { return x; }\n"
     "    return ((x << n) | (x >> (32 - n))).trunc_u32();\n"
     "}\n"},
    {"rotl64",
     "fn rotl64(x: u64, r: i64) u64 {\n"
     "    let n = r & 63;\n"
     "    if (n == 0) { return x; }\n"
     "    return (x << n) | ushr64(x, 64 - n);\n"
     "}\n"},

    {"bswap32",
     "fn bswap32(x: u32) u32 {\n"
     "    let b0: u32 = (x & 255).trunc_u32();\n"
     "    let b1: u32 = ((x >> 8) & 255).trunc_u32();\n"
     "    let b2: u32 = ((x >> 16) & 255).trunc_u32();\n"
     "    let b3: u32 = ((x >> 24) & 255).trunc_u32();\n"
     "    return ((b0 << 24) | (b1 << 16) | (b2 << 8) | b3).trunc_u32();\n"
     "}\n"},
    {"bswap64",
     "fn bswap64(x: u64) u64 {\n"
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

    {"memcpy",
     "fn memcpy(dst: *u8, src: *u8, n: i64) *u8 {\n"
     "    var i = 0;\n"
     "    while (i < n) {\n"
     "        dst[i] = src[i];\n"
     "        i = i + 1;\n"
     "    }\n"
     "    return dst;\n"
     "}\n"},
    {"memset",
     "fn memset(dst: *u8, c: i64, n: i64) *u8 {\n"
     "    var i = 0;\n"
     "    while (i < n) {\n"
     "        dst[i] = c.trunc_u8();\n"
     "        i = i + 1;\n"
     "    }\n"
     "    return dst;\n"
     "}\n"},
    {"memcmp",
     "fn memcmp(a: *u8, b: *u8, n: i64) i32 {\n"
     "    var i = 0;\n"
     "    while (i < n) {\n"
     "        let x = a[i];\n"
     "        let y = b[i];\n"
     "        if (x != y) { return (x - y).trunc_i32(); }\n"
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
