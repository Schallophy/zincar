#include "ztr/options.h"
#include <iostream>

#ifndef ZTR_VERSION
#define ZTR_VERSION "0.1.0"
#endif
#ifndef ZTR_CLANG_VERSION
#define ZTR_CLANG_VERSION "18.1.3"
#endif

namespace ztr {

void printVersion() {
    std::cout << "zincartr " << ZTR_VERSION << " (Clang " << ZTR_CLANG_VERSION << " LibTooling)\n";
}

void printHelp() {
    std::cout <<
"usage: zincartr [options] INPUT.c -o OUTPUT.zcr\n"
"\n"
"Translate a C translation unit (after Clang preprocessing and semantic\n"
"analysis) into deterministic Zincar source. Only the requested entry\n"
"functions and the definitions they reach are emitted. Generated modules\n"
"use the mainline `unsafe module <name>;` header. Scalar C float/double\n"
"maps to ordinary Zincar f32/f64; run --list-features for the exact subset.\n"
"\n"
"options:\n"
"  -o FILE                 output Zincar source\n"
"  --module NAME           Zincar module name (default: translated)\n"
"  --entry NAME            public C function to translate (repeatable)\n"
"  -D NAME[=VALUE]         preprocessor definition (repeatable)\n"
"  -I DIR                  preprocessor include directory (repeatable)\n"
"  --target TRIPLE         Clang target triple (default x86_64-unknown-linux-gnu)\n"
"  --license-file FILE     preserve a license text in the generated header\n"
"  --source-handoff        emit versioned metadata for Zincar source rendering\n"
"  --list-features         print the supported C feature summary\n"
"  --version               print translator and Clang version\n"
"  -h, --help              show this help\n";
}

void printFeatures() {
    std::cout <<
"Supported C subset (v0.1):\n"
"  - integer types: _Bool, char, signed/unsigned 8/16/32/64-bit integers\n"
"  - scalar floats in reachable functions: C float -> f32, double -> f64 for\n"
"    locals, parameters and returns (not main); + - * /, unary -, comparisons,\n"
"    assignments/compound assignments, ++/--, conditional/logical operators\n"
"    with explicit nonzero truth tests (NaN is true); exact IEEE literals via\n"
"    f32_from_bits/f64_from_bits and int<->float/f32<->f64 conversions\n"
"  - enums (mapped to named i32/u32 constants), typedefs\n"
"  - pointers, pointer arithmetic (byte-scaled), pointer comparisons, null\n"
"  - fixed local arrays of scalar elements, array-to-pointer decay\n"
"  - structs with scalar/pointer fields when C layout equals Zincar layout\n"
"  - functions: declarations/definitions/direct calls, recursion, void\n"
"  - local/global scalar variables with constant initialization\n"
"  - if/else, while, do/while, for, switch (no fallthrough), break/continue\n"
"  - arithmetic/bitwise/shift/comparison/logical operators, assignments,\n"
"    compound assignment, prefix/postfix ++/--, conditional operator\n"
"  - sizeof, integer-literal constant expressions, casts between integers/pointers\n"
"  - string literals (NUL-terminated, byte escapes), char literals\n"
"  - macros and conditional compilation through Clang preprocessing\n"
"  - builtins: memcpy, memset, memcmp, bswap32/64, rotateleft32/64,\n"
"    __builtin_assume (dropped), __builtin_expect, empty compiler barrier asm\n"
"Unsupported (reported as errors, never silently skipped):\n"
"  - long double, _FloatN/__float128/non-standard floats, _Complex,\n"
"    floating-point arrays/slices/struct fields, float pointers or\n"
"    address-taken float locals, typed float globals, float varargs\n"
"  - FENV_ACCESS/FENV_ROUND/rounding-mode/fast-math/contraction pragmas and\n"
"    math/libm/external function calls\n"
"  - 128-bit integers, bitfields, unions, VLAs, flexible arrays\n"
"  - struct arrays/embedded array fields, packed/misaligned C layouts,\n"
"    struct value arguments/returns, function pointers, variadic functions\n"
"  - goto/labels, non-empty inline asm, switch fallthrough, GNU statement exprs\n"
"  - non-constant global initializers, global arrays/structs/pointers,\n"
"    static locals, heap malloc/free, external libc calls\n";
}

bool parseOptions(int argc, char** argv, Options& opt, std::string& error) {
    auto need = [&](int& i, const char* what) -> std::string {
        if (i + 1 >= argc) { error = std::string("missing argument after ") + what; return {}; }
        return argv[++i];
    };
    for (int i = 1; i < argc; ++i) {
        std::string a = argv[i];
        if (a == "-h" || a == "--help") { opt.showHelp = true; continue; }
        if (a == "--version") { opt.showVersion = true; continue; }
        if (a == "--source-handoff") { opt.sourceHandoff = true; continue; }
        if (a == "--list-features") { opt.listFeatures = true; continue; }
        if (a == "-o") { opt.output = need(i, "-o"); if (!error.empty()) return false; continue; }
        if (a.rfind("-o", 0) == 0 && a.size() > 2) { opt.output = a.substr(2); continue; }
        if (a == "--module") { opt.module = need(i, "--module"); if (!error.empty()) return false; continue; }
        if (a == "--target") { opt.target = need(i, "--target"); if (!error.empty()) return false; continue; }
        if (a == "--entry") { opt.entries.push_back(need(i, "--entry")); if (!error.empty()) return false; continue; }
        if (a == "--license-file") { opt.licenseFile = need(i, "--license-file"); if (!error.empty()) return false; continue; }
        if (a == "-D" || a.rfind("-D", 0) == 0) {
            std::string v = (a == "-D") ? need(i, "-D") : a.substr(2);
            if (!error.empty()) return false;
            opt.definitions.push_back(v); continue;
        }
        if (a == "-I" || a.rfind("-I", 0) == 0) {
            std::string v = (a == "-I") ? need(i, "-I") : a.substr(2);
            if (!error.empty()) return false;
            opt.includeDirs.push_back(v); continue;
        }
        if (!a.empty() && a[0] == '-') { error = "unknown option: " + a; return false; }
        if (!opt.input.empty()) { error = "only one input file is supported"; return false; }
        opt.input = a;
    }
    if (!opt.showHelp && !opt.showVersion && !opt.listFeatures) {
        if (opt.input.empty()) { error = "no input file"; return false; }
        if (opt.output.empty()) { error = "no output file (-o)"; return false; }
        if (opt.entries.empty()) { error = "at least one --entry is required"; return false; }
    }
    return error.empty();
}

} // namespace ztr
