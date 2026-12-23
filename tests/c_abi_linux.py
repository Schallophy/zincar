"""Exercise Linux x86-64 C interop, or only cross-emit on a supported host."""
import argparse
from pathlib import Path
import os
import platform
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "bin/zincar"
SRC = ROOT / "tests/fixtures/c-abi"
MODULES = SRC / "modules"
EXPECTED_EXPORTS = ("value", "left_value", "right_value")
CC = os.environ.get("CC", "cc")
CLANG = os.environ.get("CLANG", "clang")


def run(work, args, *, reject=False, message=None):
    p = subprocess.run(args, cwd=work, capture_output=True, timeout=180)
    if reject:
        if p.returncode not in (1, 2) or p.stdout or message not in p.stderr:
            raise AssertionError((args, p.returncode, p.stdout[:200], p.stderr, message))
    elif p.returncode:
        raise AssertionError((args, p.returncode, p.stderr))
    return p.stdout


def linked(work, backend, opt):
    src = work / ("interop.s" if backend == "native" else "interop.ll")
    flags = ["--opt"] if opt else []
    emitted = run(work, [DRIVER, "emit-c-abi", SRC / "interop.zcr", "--safe", "--backend=" + backend, *flags])
    src.write_bytes(emitted)
    if backend == "native":
        run(work, ["as", "--64", src, "-o", "interop.o"])
    else:
        run(work, [CLANG, "-c", "-O2" if opt else "-O0", src, "-o", "interop.o"])
    names = run(work, ["nm", "-g", "interop.o"]).decode().splitlines()
    defined = {line.split()[-1] for line in names if line.split()[-2] != "U"}
    missing = {line.split()[-1] for line in names if line.split()[-2] == "U"}
    assert defined == {"roundtrip", "dispatch", "reorder", "alignment"}, names
    assert missing == {"c_echo", "c_pack", "rax", "dispatch_L1", "c_stack_low_bits"}, names
    # The host's definitions are not optional; no placeholder bodies.
    run(work, [CC, "-no-pie", "incomplete.o", "interop.o", "-o", "bad"],
        reject=True, message=b"c_echo")
    run(work, [CC, "-no-pie", "host.o", "entry_align.o", "interop.o", "-o", "probe"])
    run(work, [work / "probe"])
    print("C host -> Zincar -> C:", backend, "opt" if opt else "plain", "PASS")


SCALARS = (
    ("i8", "int8_t", "INT8_MIN"), ("i16", "int16_t", "INT16_MIN"),
    ("i32", "int32_t", "INT32_MIN"), ("i64", "int64_t", "INT64_MIN"),
    ("u8", "uint8_t", "UINT8_MAX"), ("u16", "uint16_t", "UINT16_MAX"),
    ("u32", "uint32_t", "UINT32_MAX"), ("u64", "uint64_t", "UINT64_MAX"),
)


def scalar_linked(work, backend, opt):
    src = work / "scalar.zcr"
    z = ['extern "C" fn c_note(x: u32) void;',
         'extern "C" fn c_dirty() i8;',
         'extern "C" fn c_dirty16() u16;',
         'extern "C" fn c_dirty32() i32;',
         'extern "C" fn c_reg_i8(x: i8) i64;',
         'extern "C" fn c_reg_u16(x: u16) u64;',
         'export "C" fn z_reg_i8(x: i8) i64 { unsafe { return c_reg_i8(x); } }',
         'export "C" fn z_reg_u16(x: u16) u64 { unsafe { return c_reg_u16(x); } }',
         'export "C" fn z_note(x: u32) void { unsafe { c_note(x); } }',
         'export "C" fn z_dirty_arg(x: i8) i64 { return x; }',
         'export "C" fn z_dirty_ret() i64 { unsafe { return c_dirty(); } }',
         'export "C" fn z_dirty_ret16() u64 { unsafe { return c_dirty16(); } }',
         'export "C" fn z_dirty_ret32() i64 { unsafe { return c_dirty32(); } }',
         'export "C" fn z_dirty_arg7(a:i64,b:i64,c:i64,d:i64,e:i64,f:i64,g:i16) i64 { return g; }',
         'export "C" fn z_void_bare() void { return; }']
    c = ["#include <stdint.h>", "static uint32_t seen;",
         "void c_note(uint32_t x) { seen = x; }",
         # These separately compiled C callees widen a narrow register input;
         # older optimized Clang relies on the caller's extension here.
         "int64_t c_reg_i8(int8_t x) { return x; }",
         "uint64_t c_reg_u16(uint16_t x) { return x; }",
         "extern int64_t z_reg_i8(int8_t x);",
         "extern uint64_t z_reg_u16(uint16_t x);",
         "extern void z_note(uint32_t x);", "extern int64_t z_dirty_ret(void);",
         "extern uint64_t z_dirty_ret16(void);", "extern int64_t z_dirty_ret32(void);",
         "extern int64_t dirty_arg(void);", "extern int64_t dirty_arg7(void);",
         "extern int64_t dirty_forward_i8(void);", "extern uint64_t dirty_forward_u16(void);",
         "extern void z_void_bare(void);"]
    checks = ["if (dirty_arg() != -128 || z_dirty_ret() != -128) return 50;",
              "if (dirty_arg7() != -32768) return 52;",
              "if (z_dirty_ret16() != UINT16_MAX || z_dirty_ret32() != INT32_MIN) return 53;",
              "if (z_reg_i8(INT8_MIN) != INT8_MIN || z_reg_u16(UINT16_MAX) != UINT16_MAX) return 54;",
              "if (dirty_forward_i8() != INT8_MIN || dirty_forward_u16() != UINT16_MAX) return 55;",
              "z_note(UINT32_MAX); z_void_bare();", "if (seen != UINT32_MAX) return 51;"]
    # Every scalar occupies a register and an overflow slot on each boundary.
    # Different first/last values catch incorrect slot selection and ordering.
    for i, (t, ct, edge) in enumerate(SCALARS, 1):
        z_sig = ", ".join(f"{x}: {t}" for x in "abcdefgh")
        c_sig = ", ".join(f"{ct} {x}" for x in "abcdefgh")
        c.append(f"{ct} c_{t}({c_sig}) {{ (void)a; (void)b; (void)c; "
                 "(void)d; (void)e; (void)f; (void)g; return h; }")
        c.append(f"extern {ct} z_{t}({c_sig});")
        c.append(f"extern {ct} zr_{t}({c_sig});")
        c.append(f"extern {ct} zcall_{t}({c_sig});")
        z.extend((
            f'extern "C" fn c_{t}({z_sig}) {t};',
            f'export "C" fn z_{t}({z_sig}) {t} {{ unsafe {{ return c_{t}(a,b,c,d,e,f,g,h); }} }}',
            f'export "C" fn zr_{t}({z_sig}) {t} {{ return a; }}',
            f'export "C" fn zcall_{t}({z_sig}) {t} {{ return zr_{t}(h,b,c,d,e,f,g,a); }}',
        ))
        args = "1,2,3,4,5,6,7," + edge
        checks.append(f"if (z_{t}({args}) != {edge} || zr_{t}({args}) != 1 "
                      f"|| zcall_{t}({args}) != {edge}) return {i};")
    src.write_text("\n".join(z))
    (work / "scalar.c").write_text("\n".join(c + ["int main(void) {", *checks, "return 0;", "}"]))
    (work / "dirty.S").write_text(
        ".text\n.globl dirty_arg\ndirty_arg:\n"
        "movabs $0xdeadbeef11223380, %rdi\njmp z_dirty_arg\n"
        ".globl c_dirty\nc_dirty:\nmovabs $0xdeadbeef11223380, %rax\nret\n"
        ".globl dirty_forward_i8\ndirty_forward_i8:\n"
        "movabs $0xdeadbeef11223380, %rdi\njmp z_reg_i8\n"
        ".globl dirty_forward_u16\ndirty_forward_u16:\n"
        "movabs $0xdeadbeef1122ffff, %rdi\njmp z_reg_u16\n"
        ".globl dirty_arg7\ndirty_arg7:\n"
        "sub $8, %rsp\nmovabs $0xdeadbeef11228000, %rax\n"
        "mov %rax, (%rsp)\ncall z_dirty_arg7\nadd $8, %rsp\nret\n"
        ".globl c_dirty16\nc_dirty16:\nmovabs $0xdeadbeef1122ffff, %rax\nret\n"
        ".globl c_dirty32\nc_dirty32:\nmovabs $0xdeadbeef80000000, %rax\nret\n"
        '.section .note.GNU-stack,"",@progbits\n')
    path = work / ("scalar.s" if backend == "native" else "scalar.ll")
    flags = ["--opt"] if opt else []
    path.write_bytes(run(work, [DRIVER, "emit-c-abi", src, "--safe", "--backend=" + backend, *flags]))
    if backend == "native":
        run(work, ["as", "--64", path, "-o", "scalar.o"])
    else:
        run(work, [CLANG, "-c", "-O2" if opt else "-O0", path, "-o", "scalar.o"])
    names = run(work, ["nm", "-g", "scalar.o"]).decode().splitlines()
    defined = {line.split()[-1] for line in names if line.split()[-2] != "U"}
    expected = {f"{p}_{t}" for t, _, _ in SCALARS for p in ("z", "zr", "zcall")}
    assert defined == expected | {
        "z_note", "z_dirty_arg", "z_dirty_ret", "z_dirty_arg7",
        "z_dirty_ret16", "z_dirty_ret32", "z_void_bare", "z_reg_i8", "z_reg_u16"
    }, names
    for cc in (CC, CLANG):
        run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-no-pie",
                   "scalar.c", "dirty.S", "scalar.o", "-o", "scalar"])
        run(work, [work / "scalar"])
    print("Eight C integer widths, void, and dirty excess bits:", backend,
          "opt" if opt else "plain", "PASS")


def pointer_emit(work, backend, opt):
    flags = ["--opt"] if opt else []
    emitted = run(work, [DRIVER, "emit-c-abi", SRC / "pointers.zcr", "--safe",
                         "--backend=" + backend, *flags])
    if backend == "llvm":
        for want in (b'declare void @"c_bump"(ptr', b'define i32 @"z_view"(ptr',
                     b'inttoptr i64', b'ptrtoint ptr', b'define ptr @"z_borrow"', b'call ptr @"c_choose"', b'ret ptr', b'call void @"c_bump"(ptr'):
            assert want in emitted, want
    return emitted


def pointer_linked(work, backend, opt):
    path = work / ("pointers.s" if backend == "native" else "pointers.ll")
    path.write_bytes(pointer_emit(work, backend, opt))
    if backend == "native":
        run(work, ["as", "--64", path, "-o", "pointers.o"])
    else:
        run(work, [CLANG, "-c", "-O2" if opt else "-O0", path, "-o", "pointers.o"])
    for cc in (CC, CLANG):
        run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-no-pie",
                   SRC / "pointers.c", "pointers.o", "-o", "pointers"])
        run(work, [work / "pointers"])
    print("C borrowed pointers, NULL, aliasing and register/stack slots:",
          backend, "opt" if opt else "plain", "PASS")


def fncast_linked(work, backend, opt):
    flags = ["--opt"] if opt else []
    emitted = run(work, [DRIVER, "emit-c-abi", SRC / "fncast.zcr", "--safe",
                         "--backend=" + backend, *flags])
    path = work / ("fncast.s" if backend == "native" else "fncast.ll")
    path.write_bytes(emitted)
    obj = work / "fncast.o"
    if backend == "native":
        run(work, ["as", "--64", path, "-o", obj])
    else:
        run(work, [CLANG, "-c", "-O2" if opt else "-O0", path, "-o", obj])
    for cc in (CC, CLANG):
        exe = work / ("fncast-" + backend + ("-opt" if opt else "-plain") +
                      ("-clang" if cc == CLANG else "-cc"))
        run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-no-pie",
                   SRC / "fncast.c", obj, "-o", exe])
        run(work, [exe])
    print("C typed function-pointer casts:", backend, "opt" if opt else "plain", "PASS")


def cstruct_linked(work, backend, opt):
    flags = ["--opt"] if opt else []
    emitted = run(work, [DRIVER, "emit-c-abi", SRC / "cstructs.zcr", "--safe",
                         "--backend=" + backend, *flags])
    if backend == "llvm":
        for want in (b'declare void @"c_fill_complex"(ptr', b'define i64 @"z_fill_complex"(ptr',
                     b'call void @"c_fill_complex"(ptr', b'define i64 @"z_size_complex"()',
                     b'call ptr @"c_link_next"(ptr', b'define ptr @"z_link_forward"(ptr'):
            assert want in emitted, want
    else:
        for want in (b".extern c_fill_complex", b".globl z_fill_complex",
                     b".globl z_size_complex", b".globl z_link_forward"):
            assert want in emitted, want
    path = work / ("cstructs.s" if backend == "native" else "cstructs.ll")
    path.write_bytes(emitted)
    obj = work / "cstructs.o"
    if backend == "native":
        run(work, ["as", "--64", path, "-o", obj])
    else:
        run(work, [CLANG, "-c", "-O2" if opt else "-O0", path, "-o", obj])
    for cc in (CC, CLANG):
        exe = work / ("cstructs-" + backend + ("-opt" if opt else "-plain") +
                      ("-clang" if cc == CLANG else "-cc"))
        run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-no-pie",
                   SRC / "cstructs.c", obj, "-o", exe])
        run(work, [exe])
    print("C extern aggregates, layout queries and pointer field access:",
          backend, "opt" if opt else "plain", "PASS")


def aggregates_linked(work, backend, opt):
    flags = ["--opt"] if opt else []
    emitted = run(work, [DRIVER, "emit-c-abi", SRC / "aggregates.zcr", "--safe",
                         "--backend=" + backend, *flags])
    if backend == "llvm":
        for want in (b'%zcr.cagg.', b'byval(%zcr.cagg.', b'sret(%zcr.cagg.',
                     b'define { i64, i64 } @"z_make_pair"',
                     b'declare void @"c_make_rect"(ptr sret(%zcr.cagg.',
                     b'define double @"z_rect_x"(ptr byval(%zcr.cagg.'):
            assert want in emitted, want
    else:
        for want in (b".Lzcr.cabi.words.z_make_pair", b".globl z_make_pair",
                     b"call .Lzcr.cabi.words.c_make_pair", b".Lzcr.cabi.icall."):
            assert want in emitted, want
    path = work / ("aggregates.s" if backend == "native" else "aggregates.ll")
    path.write_bytes(emitted)
    obj = work / "aggregates.o"
    if backend == "native":
        run(work, ["as", "--64", path, "-o", obj])
    else:
        run(work, [CLANG, "-c", "-O2" if opt else "-O0", path, "-o", obj])
    for cc in (CC, CLANG):
        exe = work / ("aggregates-" + backend + ("-opt" if opt else "-plain") +
                      ("-clang" if cc == CLANG else "-cc"))
        run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-no-pie",
                   SRC / "aggregates.c", obj, "-o", exe])
        run(work, [exe])
    print("C by-value aggregates, HFA/sret, callbacks and indirect calls:",
          backend, "opt" if opt else "plain", "PASS")


def extended_linked(work, backend, opt):
    flags = ["--opt"] if opt else []
    emitted = run(work, [DRIVER, "emit-c-abi", SRC / "extended.zcr", "--safe",
                         "--backend=" + backend, *flags])
    if backend == "llvm":
        for want in (b'@"z_enum"', b'@"z_bits_make"', b'@"z_ptr2_local"',
                     b'@"z_var_export"', b'@"c_var_sum"', b'call i64 (i32, ...)',
                     b'byval(%zcr.cagg.'):
            assert want in emitted, want
    else:
        for want in (b".globl z_enum", b".globl z_ptr2_local", b".extern c_var_sum",
                     b".Lzcr.cabi.icall."):
            assert want in emitted, want
    path = work / ("extended.s" if backend == "native" else "extended.ll")
    obj = work / "extended.o"
    path.write_bytes(emitted)
    if backend == "native":
        run(work, ["as", "--64", path, "-o", obj])
    else:
        run(work, [CLANG, "-c", "-O2" if opt else "-O0", path, "-o", obj])
    for cc in (CC, CLANG):
        exe = work / ("extended-" + backend + ("-opt" if opt else "-plain") +
                      ("-clang" if cc == CLANG else "-cc"))
        run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-no-pie",
                   SRC / "extended.c", obj, "-o", exe])
        run(work, [exe])
    print("C enums, layouts, bitfields, flexible arrays, floats, pointers and variadics:",
          backend, "opt" if opt else "plain", "PASS")


def cstruct_errors(work):
    f = work / "bad-cstruct.zcr"
    good = 'extern "C" fn ok() i64; export "C" fn z() i64 { return 0; }'
    raw_cases = [
        ('extern "C" struct S { a: f32 : 3; } ' + good,
         b"C bitfield requires an integer scalar type"),
        ('extern "C" struct S { a: u8 : 9; } ' + good,
         b"exceeds its declared integer type"),
        ('extern "C" struct S { a: []u8; b: u8; } ' + good,
         b"flexible array member must be the last field"),
        ('extern "C" union U { a: []u8; } ' + good,
         b"flexible array member is not allowed in a C union"),
        ('extern "C" struct S { a: ****************i32; } ' + good,
         b"pointer depth too deep (limit 15)"),
        ('extern "C" struct __declspec(deprecated) S { a: u8; } ' + good,
         b"unsupported C attribute"),
        ('extern "C" struct S { a: S; } ' + good,
         b"layout cycle"),
        ('struct R { a: u8; } extern "C" struct S { r: R; } ' + good,
         b"ordinary Zincar record types"),
        ('extern "C" struct S { a: u8; } struct R { s: S } ' + good,
         b"ordinary records cannot contain"),
        ('export "C" struct S { a: u8; } ' + good,
         b"declared with extern, not export"),
        ('struct R { a: u8; } extern "C" fn imp(r: R) i64; export "C" fn z() i64 { return 0; }',
         b"C ABI does not accept record values"),
        ('struct R { a: u8; } extern "C" fn imp(cb: extern "C" fn(R) i64) void; export "C" fn z() i64 { return 0; }',
         b"C ABI does not accept record values"),
        ('extern "C" struct S { a: u8; } export "C" fn imp() S { return 0; }',
         b"record type mismatch"),
        ('extern "C" struct S { a: u8; } export "C" fn imp(s: S) i64 { s.a = 1; return 0; }',
         b"record field assignment requires a var binding"),
        ('extern "C" struct A { a: [2]u8; } export "C" fn imp() A { return A { a: 0 }; }',
         b"C array fields require an array initializer"),
        ('extern "C" struct S { a: u8; } extern "C" fn imp(p: *S) i64; export "C" fn z() i64 { return 0; }',
         b"borrowed pointer declaration requires unsafe fn"),
        ('extern "C" struct S { a: u8; } export "C" unsafe fn imp(p: *S) *S { return p; }',
         b"borrows(parameter)"),
        ('extern "C" struct S { a: u8; } export "C" unsafe fn imp(p: *S) *S { return null; }',
         b"borrows(parameter)"),
        ('extern "C" struct S { inner: struct { x: u8; }; } ' + good,
         b"anonymous nested C struct/union/enum fields"),
        ('extern "C" struct S { a: u8; } __attribute__((aligned(3))) ' + good,
         b"power-of-two alignment"),
        ('extern "C" struct S { a: u8; } export "C" unsafe fn f(p: *S) i64 { return p.nope; }',
         b"has no fields nope"),
        ('extern "C" struct S { a: u8; } export "C" fn f() i64 { return offsetof(S, missing); }',
         b"C aggregate has no field missing"),
        ('extern "C" struct S { a: u8; } export "C" fn f() i64 { return offsetof(*S, a); }',
         b"offsetof requires an extern"),
        ('struct R { a: u8; } export "C" fn f() i64 { return alignof(R); }',
         b"ordinary Zincar records do not have a C layout"),
        ('extern "C" struct Inner { a: u8; } extern "C" struct Outer { inner: Inner; } '
         'export "C" unsafe fn f(p: *Outer) void { p.inner = p.inner; }',
         b"aggregate values cannot be assigned as a whole"),
        ('extern "C" struct Inner { a: u8; } extern "C" struct Outer { arr: [1]Inner; } '
         'export "C" unsafe fn f(p: *Outer) void { p.arr[0] = p.arr[0]; }',
         b"aggregate elements cannot be assigned as a whole"),
        ('extern "C" struct Inner { a: u8; } extern "C" struct Outer { b: u8; } '
         'extern "C" unsafe fn c(p: *Inner) void; '
         'export "C" unsafe fn f(p: *Outer) void { c(p); }',
         b"matching *Name pointer"),
        ('extern "C" struct S { a: u8; } extern "C" fn f(cb: extern "C" fn(*S) *bool) void; ' + good,
         b"C function pointer result requires"),
        ('extern "C" struct S { p: *i32; } '
         'export "C" unsafe fn f(q: *S) void { var a: [1]i32 = [0]; q.p = ptr(a); }',
         b"a C aggregate field cannot hold an address from this function's own alloc"),
    ]
    for source, message in raw_cases:
        f.write_text(source)
        for backend in ("native", "llvm"):
            run(work, [DRIVER, "emit-c-abi", f, "--safe", "--backend=" + backend],
                reject=True, message=message)
    safe_cases = [
        ('extern "C" struct S { a: u8; } '
         'export "C" fn f() i64 { var p: *S = 0; return p.a; }',
         b"struct member access requires an unsafe context"),
        ('extern "C" struct S { a: u8; } '
         'export "C" fn f() i64 { var p: *S = 0; p.a = 3; return 0; }',
         b"struct member access requires an unsafe context"),
    ]
    for source, message in safe_cases:
        f.write_text(source)
        for backend in ("native", "llvm"):
            run(work, [DRIVER, "emit-c-abi", f, "--safe", "--backend=" + backend],
                reject=True, message=message)
            run(work, [DRIVER, "emit-c-abi", f, "--raw", "--backend=" + backend],
                reject=False)
    print("C aggregate declaration, layout and pointer misuse rejection: PASS")


def pointer_errors(work):
    f = work / "bad-pointer.zcr"
    imp = 'extern "C" unsafe fn touch(x: *u32) void; '
    z = 'export "C" unsafe fn entry(p: *u32) void '
    expected = b"C pointer requires an original same-type parameter"
    escape = b"C borrowed pointer cannot escape its original binding"
    cases = [
        (imp + 'export "C" fn entry(p: *u32) void {}', b"requires unsafe fn"),
        ('extern "C" fn touch(p: *u32) void; ' + z + '{}', b"requires unsafe fn"),
        ('export "C" unsafe fn entry(p: *u32) *u32 { return p; }', b"and borrows(parameter)"),
        ('export "C" unsafe fn entry(p: ****************u32) void {}', b"pointer depth too deep (limit 15)"),
        ('export "C" unsafe fn entry(p: *bool) void {}', b"or borrowed pointer parameters"),
        ('export "C" unsafe fn ret(a:*u32,b:*u32) *u32 borrows(a) { return b; }',
         b"original borrowed parameter or null"),
        ('export "C" unsafe fn ret(a:*u32) *u32 borrows(a) { return 0; }',
         b"original borrowed parameter or null"),
        ('export "C" unsafe fn ret(a:*u32) *u32 borrows(a) { let null:i64 = 0; return null; }',
         b"original borrowed parameter or null"),
        ('export "C" unsafe fn ret(a:*u32) *u32 borrows(a) { let b:[1]u32=[]; return ptr(b); }',
         b"expected a borrowed C import"),
        ('export "C" unsafe fn ret(a:*u32) *u32 borrows(a) { if (1) { let a:i64=0; return a; } return a; }',
         b"original borrowed parameter or null"),
        ('export "C" unsafe fn ret(a:*i32) *u32 borrows(a) { return null; }',
         b"pointer of the result type"),
        ('export "C" unsafe fn ret(a:*u32) *u32 borrows(b) { return null; }',
         b"unknown borrow origin parameter"),
        ('extern "C" unsafe fn get(a:*u32) *u32 borrows(a); ' + z + '{ let x = get(p); }',
         b"only available through checked tail forwarding"),
        ('extern "C" unsafe fn get(a:*u32) *u32 borrows(a); '
         'export "C" unsafe fn ret(a:*u32,b:*u32) *u32 borrows(a) { return get(b); }',
         b"must borrow the original export result parameter"),
        ('extern "C" unsafe fn get(a:*u32) *u32 borrows(a); '
         'export "C" unsafe fn ret(a:*u32) *u32 borrows(a) { let b:[1]u32=[]; return get(ptr(b)); }',
         b"must borrow the original export result parameter"),
        ('export "C" unsafe fn ret(a:*u32) *u32 borrows(a) {}',
         b"may not fall through"),
        ('export "C" unsafe fn ret(a:*u32) *u32 borrows(a) { return; }',
         b"original borrowed parameter or null"),
        (imp + z + '{ touch(0); }', expected),
        (imp + z + '{ let wrong: *i64 = 0; touch(wrong); }', expected),
        (imp + z + '{ let a: [1]i32 = []; touch(ptr(a)); }', expected),
        (imp + z + '{ let a: [1]u32 = []; touch(ptr(a)); }', expected),
        (imp + z + '{ var a: [1]u32 = []; let alias: [1]u32 = a; touch(ptr(alias)); }',
         b'fixed array is not a scalar'),
        (imp + z + '{ let p1:*u32 = p; touch(p1); }', escape),
        (imp + z + '{ touch("x"); }', expected),
        (imp + z + '{ touch(ptr("x")); }', expected),
        (imp + z + '{ touch(ptr(p)); }', expected),
        (imp + z + '{ touch(p + 0); }', expected),
        (imp + z + '{ p[1] = 0; }', b"literal subscript [0]"),
        (imp + z + '{ let x = ptr(p); }', b"C borrowed pointer cannot be extracted"),
        ('fn helper(x: *u32) {} ' + z + '{ helper(p); }', escape),
        ('extern "C" fn integer(x: u64) void; ' + z + '{ integer((p + 0).trunc_u64()); }', escape),
        (z + '{} export "C" fn caller() void { let a: [1]u32 = []; entry(ptr(a)); }',
         b"C borrowed pointer calls require unsafe"),
    ]
    for source, message in cases:
        f.write_text(source)
        for backend in ("native", "llvm"):
            run(work, [DRIVER, "emit-c-abi", f, "--raw", "--backend=" + backend],
                reject=True, message=message)
    # Keep the public checked path as a separate regression: the ordinary
    # helper cannot receive a raw pointer even before hosted provenance checks.
    f.write_text('fn helper(x: *u32) {} ' + z + '{ helper(p); }')
    for backend in ("native", "llvm"):
        for mode in ([], ["--safe"]):
            run(work, [DRIVER, "emit-c-abi", f, "--backend=" + backend, *mode],
                reject=True, message=b"parameter of safe function x is a raw pointer/array")
    print("C borrowed pointer origin, scope and unsupported types: PASS")


def float_bridge(work, opt, emit_only=False):
    flags = ["--opt"] if opt else []
    src = SRC / "float_bridge.zcr"
    args = [DRIVER, "emit-c-abi", src, "--safe", *flags]
    for backend in ("native", "llvm"):
        out = run(work, [*args, "--backend=" + backend])
        obj = work / ("float_bridge.s" if backend == "native" else "float_bridge.ll")
        if backend == "native":
            assert all(x in out for x in (b"movd xmm0, eax", b"movq xmm0, rax",
                                          b"movd eax, xmm7", b"mov [rsp+", b"call c_mix"))
        else:
            assert all(x in out for x in (b'declare float @"c_f32"(float', b'define double @"z_round64"(double',
                                          b'bitcast i32', b'trunc i64', b'zext i32', b'call double'))
        if emit_only:
            continue
        obj.write_bytes(out)
        assemble = ["as", "--64"] if backend == "native" else [CLANG, "-c", "-O2" if opt else "-O0"]
        run(work, [*assemble, obj, "-o", "float_bridge.o"])
        for cc in dict.fromkeys((CC, CLANG)):
            for level in ("-O0", "-O2"):
                run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", level, "-no-pie",
                           SRC / "float_bridge.c", "float_bridge.o", "-o", "float_bridge"])
                run(work, [work / "float_bridge"])
        print(backend, "C float transport and mixed register/stack:", "opt" if opt else "plain", "PASS")


def native_float_symbol(work):
    # Object-only: C identifiers that spell Intel registers must remain symbols.
    src = work / "float_symbols.zcr"
    src.write_text('extern "C" fn r10(x:f32) f32;\n'
                   'export "C" fn r11(x:f32) f32 { unsafe { return r10(x); } }\n')
    asm = work / "float_symbols.s"
    asm.write_bytes(run(work, [DRIVER, "emit-c-abi", src, "--backend=native"]))
    run(work, ["as", "--64", asm, "-o", "float_symbols.o"])
    symbols = run(work, ["nm", "-g", "float_symbols.o"]).splitlines()
    assert {tuple(line.split()[-2:]) for line in symbols} == {(b"U", b"r10"), (b"T", b"r11")}
    relocs = run(work, ["readelf", "-rW", "float_symbols.o"]).splitlines()
    assert any(b"R_X86_64_PLT32" in line.split() and b"r10" in line.split() for line in relocs)
    print("Native float C names: direct external symbol relocation PASS")


def float_errors(work):
    bad = work / "bad-float.zcr"
    cases = [
        ('export "C" fn z(x:f32) f64 { return x; }', b"expected f64"),
        ('export "C" fn z(x:f32) i64 { let y: i64 = x; return y; }',
         b"C float cannot be used as an ordinary Zincar value"),
        ('export "C" fn z(x:f64) f64 { let y: f32 = 1.0f; return x + y; }',
         b"expected f64; use an explicit conversion"),
        ('export "C" fn z(x:f64) f64 { return x + 1; }', b"expected f64"),
        ('export "C" fn z(x:f32) f32 { return x + 1.0f64; }',
         b"expected f32; use an explicit conversion"),
        ('extern "C" fn c(x:f32) f32; export "C" fn z(x:i64) f32 { unsafe { return c(x); } }',
         b"expected f32"),
        ('fn ordinary(x:f128) i64 { return 0; } export "C" fn z() i64 { return 0; }', b"Unknown type"),
        ('export "C" unsafe fn z(x:****************f64) i64 { return 0; }', b"pointer depth too deep (limit 15)"),
        ('export "C" fn z(x:*f64) i64 { return 0; }', b"borrowed pointer declaration requires unsafe fn"),
        ('export "C" fn f(...) i32 { return 0; }', b"variadic C function requires at least one fixed parameter"),
        ('extern "C" fn f(cb: extern "C" fn(...) i32) void; export "C" fn z() i64 { return 0; }',
         b"variadic C function pointer requires at least one fixed parameter"),
    ]
    for source, message in cases:
        bad.write_text(source)
        for backend in ("native", "llvm"):
            run(work, [DRIVER, "emit-c-abi", bad, "--raw", "--backend=" + backend],
                reject=True, message=message)
    print("C float, float pointer and variadic misuse rejection: PASS")


def module_flags(source_dir):
    source_dir = str(source_dir).rstrip("/") + "/"
    return [arg for name in ("left.zcr", "right.zcr", "leaf.zcr",
                             "ffi_shared.zcr", "ffi_peer.zcr")
            for arg in ("--module-source", source_dir + name)]


def emit_named(work, emit_cmd, source, backend, opt, target_flag="", cwd=None, env=None):
    args = [*emit_cmd, str(source), "--safe", "--backend=" + backend]
    args += module_flags(source.parent)
    if target_flag:
        args.append(target_flag)
    if opt:
        args.append("--opt")
    p = subprocess.run(args, cwd=cwd or work, env=env, capture_output=True, timeout=180)
    if p.returncode:
        raise AssertionError((args, p.returncode, p.stdout[:200], p.stderr))
    return p.stdout


def check_ordinary_and_errors(work, build_cmd, emit_cmd, source_dir, *,
                              target_flag="", cwd=None, env=None):
    run_cwd = cwd or work
    source_dir = str(source_dir).rstrip("/") + "/"
    ordinary = work / "modules-ordinary"
    modules = module_flags(source_dir)
    args = [*build_cmd, source_dir + "ordinary.zcr", *modules, "-o", str(ordinary)]
    p = subprocess.run(args, cwd=run_cwd, env=env, capture_output=True, timeout=180)
    if p.returncode:
        raise AssertionError((args, p.returncode, p.stdout[:200], p.stderr))
    p = subprocess.run([str(ordinary)], cwd=run_cwd, env=env, capture_output=True, timeout=30)
    if p.returncode != 42:
        raise AssertionError(("ordinary module build exit", p.returncode, p.stdout[:200], p.stderr))
    for source, message in (
        ("transitive.zcr", b"module is not imported by this file"),
        ("private.zcr", b"module symbol is private"),
    ):
        args = [*build_cmd, source_dir + source, *modules, "-o", str(work / "modules-rejected")]
        p = subprocess.run(args, cwd=run_cwd, env=env, capture_output=True, timeout=180)
        if p.returncode not in (1, 2) or p.stdout or message not in p.stderr:
            raise AssertionError((args, p.returncode, p.stdout[:200], p.stderr, message))
        args = [*emit_cmd, source_dir + source[:-4] + "_cabi.zcr", "--safe", *modules]
        if target_flag:
            args.append(target_flag)
        p = subprocess.run(args, cwd=run_cwd, env=env, capture_output=True, timeout=180)
        if p.returncode not in (1, 2) or p.stdout or message not in p.stderr:
            raise AssertionError((args, p.returncode, p.stdout[:200], p.stderr, message))
    print("Named module resolution: ordinary build + C ABI diagnostics agree: PASS")


def named_imports_linked(work, backend, opt):
    emitted = emit_named(work, [DRIVER, "emit-c-abi"], MODULES / "named.zcr",
                         backend, opt, "--target=linux-x86_64")
    src = work / ("modules.s" if backend == "native" else "modules.ll")
    obj = work / "modules.o"
    src.write_bytes(emitted)
    if backend == "native":
        run(work, ["as", "--64", src, "-o", obj])
    else:
        run(work, [CLANG, "-c", "-O2" if opt else "-O0", src, "-o", obj])
    names = run(work, ["nm", "-g", obj]).decode().splitlines()
    defined = {line.split()[-1] for line in names if line.split()[-2] != "U"}
    missing = {line.split()[-1] for line in names if line.split()[-2] == "U"}
    assert defined == set(EXPECTED_EXPORTS), names
    assert missing == set(), names
    for cc in (CC, CLANG):
        exe = work / ("modules-" + backend + ("-opt" if opt else "-plain") +
                      ("-clang" if cc == CLANG else "-cc"))
        run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-no-pie",
                   MODULES / "modules.c", obj, "-o", exe])
        run(work, [exe])
    print("Named module imports (transitive + same-name symbols):", backend,
          "opt" if opt else "plain", "PASS")


def hosted_emit(work):
    # The verb promises Linux output; a project targeting a different OS
    # can still emit a Linux library translation unit without editing its manifest.
    manifest = work / "zincar.pkg"
    manifest.write_text('target = "windows-x86_64"\n')
    for backend, expected in (
        ("native", (b".intel_syntax noprefix\n", b".globl roundtrip\n", b".note.GNU-stack")),
        ("llvm", (b'@"roundtrip"', b'target triple = "x86_64-unknown-linux-gnu"', b"declare i64")),
    ):
        args = [DRIVER, "emit-c-abi", SRC / "interop.zcr", "--backend=" + backend]
        implicit = run(work, args)
        explicit = run(work, [*args, "--target=linux-x86_64"])
        assert implicit == explicit and all(s in implicit for s in expected), backend
        run(work, [*args, "--target=macos-x86_64"], reject=True, message=b"emit-c-abi needs")
    manifest.unlink()
    asm = run(work, [DRIVER, "emit-c-abi", SRC / "interop.zcr"])
    assert b'.note.GNU-stack' in asm
    print("Hosted source emission: Linux default and target checks: PASS")


def hosted_aliases(work):
    # Relative and absolute spellings of a regular file must not define a
    # helper twice in either hosted backend.
    helper = work / "hosted-helper.zcr"
    helper.write_text("fn hosted_value() i64 { return 42; }\n", encoding="ascii")
    entry = work / "hosted-entry.zcr"
    entry.write_text(
        'include "./hosted-helper.zcr";\n'
        f'include "{helper.resolve()}";\n'
        'export "C" fn answer() i64 { return hosted_value(); }\n',
        encoding="utf-8")
    for backend, symbol in (("native", b".globl answer\n"), ("llvm", b'@"answer"')):
        args = [DRIVER, "emit-c-abi", "--safe", "--backend=" + backend]
        relative = run(work, [*args, entry.name])
        absolute = run(work, [*args, entry.resolve()])
        assert relative == absolute and symbol in relative, backend
    print("Hosted source emission: relative and absolute include aliases: PASS")


def ffi_smoke_linked(work, backend, opt):
    flags = ["--opt"] if opt else []
    emitted = run(work, [DRIVER, "emit-c-abi", SRC / "ffi_smoke.zcr", "--safe",
                         "--backend=" + backend, *flags])
    if backend == "llvm":
        for want in (b'@"cabi..Lzcr.cabi.icall.', b"define internal i64", b"inttoptr i64",
                     b"ptrtoint ptr", b"define ptr @\"z_greeting\""):
            assert want in emitted, want
    else:
        for want in (b".Lzcr.cabi.icall.", b"call rax", b"movabs rax, OFFSET .str"):
            assert want in emitted, want
    src = work / ("ffi_smoke.s" if backend == "native" else "ffi_smoke.ll")
    obj = work / "ffi_smoke.o"
    src.write_bytes(emitted)
    if backend == "native":
        run(work, ["as", "--64", src, "-o", obj])
    else:
        run(work, [CLANG, "-c", "-O2" if opt else "-O0", src, "-o", obj])
    for cc in (CC, CLANG):
        exe = work / ("ffi_smoke-" + backend + ("-opt" if opt else "-plain") +
                      ("-clang" if cc == CLANG else "-cc"))
        run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-no-pie",
                   SRC / "ffi_smoke.c", obj, "-o", exe])
        run(work, [exe])
    print("C opaque handles, strings/buffers, callbacks and function-pointer calls:",
          backend, "opt" if opt else "plain", "PASS")


def ffi_out_emit(work, backend, opt):
    flags = ["--opt"] if opt else []
    emitted = run(work, [DRIVER, "emit-c-abi", SRC / "ffi_out.zcr", "--safe",
                         "--backend=" + backend, *flags])
    if backend == "llvm":
        for want in (b'@"c_out_i32"', b'@"c_fill"', b'@"c_err_try"',
                     b'@"c_out_fp"', b'@"c_sources"', b'define i32 @"z_make_err"',
                     b'define i64 @"z_out_i32"', b'define i64 @"z_sources_one"',
                     b'inttoptr i64', b'ptrtoint ptr'):
            assert want in emitted, want
    else:
        for want in (b".extern c_out_i32", b".extern c_fill", b".extern c_err_try",
                     b".extern c_sources", b".globl z_make_err", b".globl z_out_i32"):
            assert want in emitted, want
    return emitted


def ffi_out_linked(work, backend, opt):
    emitted = ffi_out_emit(work, backend, opt)
    path = work / ("ffi_out.s" if backend == "native" else "ffi_out.ll")
    obj = work / "ffi_out.o"
    path.write_bytes(emitted)
    if backend == "native":
        run(work, ["as", "--64", path, "-o", obj])
    else:
        run(work, [CLANG, "-c", "-O2" if opt else "-O0", path, "-o", obj])
    for cc in (CC, CLANG):
        exe = work / ("ffi_out-" + backend + ("-opt" if opt else "-plain") +
                      ("-clang" if cc == CLANG else "-cc"))
        run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-no-pie",
                   SRC / "ffi_out.c", obj, "-o", exe])
        run(work, [exe])
    print("C writable addresses, mutable buffers, out handles and cstrs:",
          backend, "opt" if opt else "plain", "PASS")


def ffi_out_errors(work):
    f = work / "bad-ffi-out.zcr"
    imp = 'extern "C" unsafe fn c_set(p: *i32) void; '
    cases = [
        ('extern "C" fn c_fill(p: mut cbytes, n: i64) void; export "C" fn z() i64 { return 0; }',
         b"C mutable byte buffer declaration requires unsafe fn"),
        ('export "C" fn z(p: mut cbytes, n: i64) i64 { return 0; }',
         b"C mutable byte buffer declaration requires unsafe fn"),
        ('extern "C" fn c_w(p: cstrs) void; export "C" fn z(p: cstrs) i64 { return 0; }',
         b"C string/byte pointer export parameter requires unsafe fn"),
        ('extern "C" unsafe fn c_out(p: out i32) void; export "C" fn z() i64 { return 0; }',
         b"C out parameter requires a C handle type"),
        ('extern "C" fn c_out(p: out cstr) void; export "C" fn z() i64 { return 0; }',
         b"C out parameter declaration requires unsafe fn"),
        ('export "C" fn z(p: out cstr) i64 { return 0; }',
         b"C out parameter declaration requires unsafe fn"),
        ('extern "C" unsafe fn c_out(p: out *u32) void; export "C" fn z() i64 { return 0; }',
         b"C out parameter requires a C handle type"),
        (imp + 'export "C" fn z() i64 { let x: i32 = 1; unsafe { c_set(&x); } return x; }',
         b"C pointer requires an original same-type parameter"),
        (imp + 'export "C" fn z(x: i32) i64 { unsafe { c_set(&x); } return x; }',
         b"C pointer requires an original same-type parameter"),
        (imp + 'export "C" fn z() i64 { var x: u32 = 1; unsafe { c_set(&x); } return 0; }',
         b"C pointer requires an original same-type parameter"),
        (imp + 'extern "C" unsafe fn c_two(a: *i32, b: *i32) void; '
         'export "C" fn z() i64 { var x: i32 = 1; unsafe { c_two(&x, &x); } return x; }',
         b"C call cannot pass the address of x more than once"),
        (imp + 'export "C" fn z() i64 { let x: i32 = 1; let p = &x; unsafe { c_set(p); } return x; }',
         b"address-of requires a writable var local"),
        ('extern "C" unsafe fn c_fill(p: mut cbytes, n: i64) void; '
         'export "C" fn z() i64 { let a: [4]u8 = [0, 0, 0, 0]; unsafe { c_fill(a, 4); } return 0; }',
         b"C mutable byte buffer argument requires writable"),
        ('extern "C" unsafe fn c_fill(p: mut cbytes, n: i64) void; '
         'export "C" fn z() i64 { let a: [2]u8 = [1, 2]; let v: []u8 = a; '
         'unsafe { c_fill(v, len(v)); } return 0; }',
         b"C mutable byte buffer argument requires writable"),
        ('extern "C" unsafe fn c_fill(p: mut cbytes, n: i64) void; '
         'export "C" fn z() i64 { unsafe { c_fill("hi", 2); } return 0; }',
         b"C mutable byte buffer argument requires writable"),
        ('extern "C" unsafe fn c_fill(p: mut cbytes, n: i64) void; '
         'export "C" unsafe fn z(p: cbytes, n: i64) void { c_fill(p, n); }',
         b"C mutable byte buffer argument requires writable"),
        ('export "C" unsafe fn z(p: cbytes) void { p[0] = 1; }',
         b"cannot write through read-only C pointer"),
        ('export "C" unsafe fn z(p: cstrs) void { p[0] = 0; }',
         b"cannot write through read-only C pointer"),
        ('extern "C" opaque H; extern "C" unsafe fn c_make(p: out H) void; '
         'export "C" fn z() i64 { var h: H = 0; unsafe { c_make(h); } return 0; }',
         b"C out handle argument requires"),
        ('extern "C" opaque H; extern "C" unsafe fn c_make(p: out H) void; '
         'export "C" fn z() i64 { let h: H = 0; unsafe { c_make(&h); } return 0; }',
         b"C out handle argument requires"),
        ('extern "C" opaque H; extern "C" unsafe fn c_make(p: out H, q: out H) void; '
         'export "C" fn z() i64 { var h: H = 0; unsafe { c_make(&h, &h); } return 0; }',
         b"C call cannot pass the address of h more than once"),
        ('extern "C" opaque H; export "C" unsafe fn z(p: out H) i32 { '
         'if (p == 1) { return 1; } if (p[1] == 0) { return 2; } let q = p; return 0; }',
         b"C out pointer can only be compared with 0"),
        ('extern "C" opaque H; export "C" unsafe fn z(p: out H) i32 { '
         'if (p[1] == 0) { return 2; } return 0; }',
         b"C out pointer only supports the literal subscript [0]"),
        ('extern "C" opaque H; export "C" unsafe fn z(p: out H) i32 { let q = p; return 0; }',
         b"C out pointer cannot escape"),
        ('extern "C" unsafe fn c_s(n: i64, p: cstrs) void; '
         'export "C" fn z() i64 { unsafe { c_s(1, "hi"); } return 0; }',
         b"C string pointer-array argument requires"),
        ('extern "C" unsafe fn c_s(n: i64, p: cstrs) void; '
         'export "C" fn z() i64 { var x: i64 = 0; unsafe { c_s(1, &x); } return 0; }',
         b"C string pointer-array argument requires"),
        ('export "C" unsafe fn z(p: cstrs) void { p[1] = 0; }',
         b"cannot write through read-only C pointer"),
    ]
    for source, message in cases:
        f.write_text(source)
        for backend in ("native", "llvm"):
            run(work, [DRIVER, "emit-c-abi", f, "--raw", "--backend=" + backend],
                reject=True, message=message)
    print("C mutable buffer, out pointer and cstrs misuse rejection: PASS")


def ffi_modules_linked(work, backend, opt):
    emitted = emit_named(work, [DRIVER, "emit-c-abi"], MODULES / "ffi_entry.zcr",
                         backend, opt, "--target=linux-x86_64")
    for prefix in (b"mod.ffi_shared.c_mod_add", b"mod.ffi_peer.c_mod_add",
                   b"mod.ffi_shared.module_callback"):
        assert prefix not in emitted, prefix
    src = work / ("ffi_modules.s" if backend == "native" else "ffi_modules.ll")
    obj = work / "ffi_modules.o"
    src.write_bytes(emitted)
    if backend == "native":
        run(work, ["as", "--64", src, "-o", obj])
    else:
        run(work, [CLANG, "-c", "-O2" if opt else "-O0", src, "-o", obj])
    names = run(work, ["nm", "-g", obj]).decode().splitlines()
    defined = {line.split()[-1] for line in names if line.split()[-2] != "U"}
    missing = {line.split()[-1] for line in names if line.split()[-2] == "U"}
    assert defined == {"module_callback", "modules_direct", "modules_forward",
                       "modules_invoke", "modules_value"}, names
    assert missing == {"c_mod_add", "c_mod_invoke", "c_mod_register"}, names
    for cc in (CC, CLANG):
        exe = work / ("ffi_modules-" + backend + ("-opt" if opt else "-plain") +
                      ("-clang" if cc == CLANG else "-cc"))
        run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2", "-no-pie",
                   MODULES / "ffi_modules.c", obj, "-o", exe])
        run(work, [exe])
    print("Named module C ABI imports, exact exports, callbacks and duplicate declarations:",
          backend, "opt" if opt else "plain", "PASS")


def ffi_module_errors(work):
    d = work / "module-conflict"
    d.mkdir()
    (d / "a.zcr").write_text(
        'module a;\nextern "C" fn c_conflict(x: i64) i64;\n'
        'pub fn fa(x: i64) i64 { unsafe { return c_conflict(x); } }\n')
    (d / "b.zcr").write_text(
        'module b;\nextern "C" fn c_conflict(x: i32) i64;\n'
        'pub fn fb(x: i32) i64 { unsafe { return c_conflict(x); } }\n')
    (d / "main.zcr").write_text(
        'use a\nuse b\nexport "C" fn entry(x: i64) i64 { return a::fa(x) + b::fb(1); }\n')
    flags = []
    for name in ("a.zcr", "b.zcr"):
        flags += ["--module-source", str(d / name)]
    for backend in ("native", "llvm"):
        run(work, [DRIVER, "emit-c-abi", d / "main.zcr", "--safe",
                   "--backend=" + backend, *flags],
            reject=True, message=b"conflicting C declaration for c_conflict")
    print("Named module conflicting C declarations: PASS")


def ffi_errors(work):
    f = work / "bad-ffi.zcr"
    imp = 'extern "C" opaque W; '
    cb = 'export "C" fn cb(v: i64, w: W) i64 { return v; } '
    cases = [
        ('export "C" opaque W;', b"opaque C types are declared with extern, not export"),
        ('extern "C" opaque W; extern "C" opaque W; export "C" fn f() i64 { return 0; }',
         b"duplicate definition"),
        ('extern "C" opaque W; extern "C" fn c(w: *W) void; ' + 'export "C" fn f() i64 { return 0; }',
         b"already has pointer representation"),
        (imp + 'export "C" fn f(w: W) i64 { if (w == 5) { return 1; } return 0; }',
         b"C handle comparison requires the same handle type or 0"),
        (imp + 'export "C" fn f(w: W) i64 { let x = w + 1; return x; }',
         b"C handle values only support"),
        (imp + 'export "C" unsafe fn f(w: W) i64 { let x = w[0]; return x; }',
         b"not a pointer/array"),
        (imp + 'export "C" unsafe fn f(w: W) i64 { let x = get64(w); return x; }',
         b"cannot be dereferenced"),
        (imp + 'export "C" fn f(w: W) i64 { let x: i64 = w; return x; }',
         b"cannot initialize i64 with opaque handle"),
        (imp + 'export "C" fn f() i64 { let w: W = 42; return 0; }',
         b"cannot initialize opaque handle with i64"),
        (imp + 'extern "C" fn c(w: W) i64; export "C" unsafe fn f() i64 { return c(7); }',
         b"C argument expects opaque handle"),
        (imp + 'export "C" fn f() i64 { let a: [2]W = []; return 0; }',
         b"C handle types are not supported as array elements"),
        (imp + 'export "C" fn f() i64 { let a: []W = 0; return 0; }',
         b"C handle types are not supported as array elements"),
        (imp + cb + 'export "C" fn f(v: i64) i64 { let g = &cb; return g(v, 0); }',
         b"C function pointer calls require unsafe"),
        ('extern "C" opaque W; fn h(v: i64) i64 { return v; } export "C" fn f() i64 { let g = &h; return 0; }',
         b'address-of requires an export "C" function'),
        ('extern "C" fn use(cb: extern "C" fn(*u32) void) void; export "C" fn z() i64 { return 0; }',
         b"C function pointer parameters require"),
        ('extern "C" fn c() str; export "C" fn z() i64 { return 0; }',
         b"C import string result requires cstr"),
        ('extern "C" fn c(s: str) u64; export "C" fn z(s: str) u64 { return c(s); }',
         b"C string/byte pointer export parameter requires unsafe fn"),
        ('extern "C" fn c(s: cstr) i64; export "C" fn z(s: cstr) i64 { return 0; }',
         b"C string/byte pointer export parameter requires unsafe fn"),
        ('extern "C" fn c(p: cbytes, n: i64) u64; export "C" fn z(p: cbytes, n: i64) u64 { return 0; }',
         b"C string/byte pointer export parameter requires unsafe fn"),
        ('extern "C" fn c() cstr; export "C" unsafe fn z() cstr { return c(); }',
         b"C export cannot return borrowed C pointer"),
        ('extern "C" fn c(p: cbytes, n: i64) u64; export "C" unsafe fn z() u64 { let x: i64 = 3; return c(x, 1); }',
         b"C byte buffer argument requires"),
        ('extern "C" fn c() cstr; export "C" unsafe fn z() i64 { let s: str = c(); return 0; }',
         b"cannot initialize str with cstr"),
        ('export "C" fn z() i64 { let s: cstr = "hi"; return 0; }',
         b"cannot initialize cstr with str"),
        (imp + cb + 'export "C" unsafe fn f(v: i64) i64 { let g = &cb; return g(v); }',
         b"C function pointer requires 2 arguments"),
        (imp + cb + 'export "C" unsafe fn f() i64 { let g = &cb; return g(1, 2); }',
         b"C argument expects opaque handle, got i64"),
    ]
    for source, message in cases:
        f.write_text(source)
        for backend in ("native", "llvm"):
            run(work, [DRIVER, "emit-c-abi", f, "--raw", "--backend=" + backend],
                reject=True, message=message)
    f.write_text('export "C" fn z(a: cstr) i64 { return 0; }')
    for verb in ("check", "emit-elf-asm"):
        run(work, [DRIVER, verb, f], reject=True, message=b"require emit-c-abi")
    f.write_text('fn main() i64 { return alignof(i64); }')
    for verb in ("check", "emit-elf-asm"):
        run(work, [DRIVER, verb, f], reject=True, message=b"C layout queries require emit-c-abi")
    print("C handle, function-pointer and buffer misuse rejection: PASS")


def hosted_app_linked(work):
    if platform.machine() not in ("x86_64", "amd64") or platform.system() != "Linux":
        return
    run(work, [DRIVER, "emit-c-abi", SRC / "ffi_app.zcr", "--c-entry", "--backend=llvm"],
        reject=True, message=b"--c-entry needs native Linux x86-64 or macOS arm64")
    asm = work / "ffi_app.s"
    asm.write_bytes(run(work, [DRIVER, "emit-c-abi", SRC / "ffi_app.zcr", "--safe", "--opt", "--c-entry"]))
    run(work, [CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-c", SRC / "ffi_app_lib.c",
               "-o", "ffi_app_lib.o"])
    run(work, ["ar", "rcs", "libffi_app.a", "ffi_app_lib.o"])
    for cc in (CC, CLANG):
        exe = work / ("ffi_app-" + ("clang" if cc == CLANG else "cc"))
        run(work, [cc, "-std=c11", "-Wall", "-Wextra", "-Werror", "-no-pie", asm,
                   "-L" + str(work), "-lffi_app", "-o", exe])
        p = subprocess.run([exe], cwd=work, capture_output=True, timeout=30)
        if p.returncode != 42 or p.stdout or p.stderr:
            raise AssertionError((cc, p.returncode, p.stdout[:200], p.stderr[:200]))
    print("Hosted --c-entry pure-Zincar app linking a static C fixture library: PASS")


GUI_GPU_MODULES = ("gui_draw.zcr", "gui_font.zcr", "gui_core.zcr", "gui_gpu.zcr", "gui_gallery.zcr")


def gui_gpu_backend(work, emit_only):
    """Compile-only emission and host-stub link/run for the pure-Zincar GL app."""
    args = [DRIVER, "emit-c-abi", ROOT / "experiments/gui/gui_gl_app.zcr",
            "--safe", "--opt"]
    for name in GUI_GPU_MODULES:
        args += ["--module-source", ROOT / "experiments/gui" / name]
    native = run(work, [*args, "--c-entry"])
    for want in (b".globl hosted_entry", b".globl main", b".globl zinui_on_key",
                 b".globl zinui_on_cursor", b".globl zinui_on_framebuffer_size",
                 b".extern glfwCreateWindow", b".extern glfwSetCursorPosCallback",
                 b".extern glDrawArraysInstanced", b".extern glBufferSubData",
                 b".extern glTexImage2D", b".extern glReadPixels",
                 b".extern glVertexAttribDivisor",
                 b".extern glfwSetWindowSize", b".extern zinui_gl_shader_source",
                 b".extern zinui_host_push_key", b".extern zinui_host_push_move_px",
                 b".extern zinui_host_next_event", b".extern getenv"):
        assert want in native, want
    assert b".extern glShaderSource" not in native, "shader pointer-to-pointer stays in the shim"
    llvm = run(work, [*args, "--backend=llvm"])
    for want in (b'@"hosted_entry"', b'@"zinui_on_key"', b'@"zinui_on_close"',
                 b'@"glfwCreateWindow"', b'@"glfwSetKeyCallback"',
                 b'@"glDrawArraysInstanced"', b'@"glBufferSubData"',
                 b'@"glTexImage2D"', b'@"glReadPixels"',
                 b'@"glVertexAttribDivisor"', b'@"glfwSetWindowSize"',
                 b'@"zinui_gl_shader_source"',
                 b'@"zinui_host_push_button"', b'@"zinui_host_push_move_px"',
                 b'@"zinui_host_next_event"', b'@"getenv"'):
        assert want in llvm, want
    if emit_only:
        print("GUI GPU GLFW/OpenGL FFI emission: PASS")
        return
    asm = work / "gui_gl.s"
    ll = work / "gui_gl.ll"
    asm.write_bytes(native)
    ll.write_bytes(llvm)
    run(work, ["as", "--64", asm, "-o", "gui_gl.o"])
    run(work, [CLANG, "-c", "-O2", ll, "-o", "gui_gl_llvm.o"])
    shim = ROOT / "experiments/gui/gui_host_shim.c"
    stub = SRC / "gui_gl_stub.c"
    run(work, [CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
               "-c", shim, "-o", "gui_shim.o"])
    run(work, [CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
               "-c", stub, "-o", "gui_stub.o"])
    run(work, [CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
               "-DZC_STUB_HOST_MAIN", "-c", stub, "-o", "gui_stub_host.o"])
    for backend, obj, stub_obj in (
        ("native", "gui_gl.o", "gui_stub.o"),
        ("llvm", "gui_gl_llvm.o", "gui_stub_host.o"),
    ):
        exe = work / ("gui_gl_" + backend)
        run(work, [CC, "-no-pie", obj, "gui_shim.o", stub_obj, "-o", exe])
        p = subprocess.run([exe], cwd=work, capture_output=True, timeout=30)
        if p.returncode != 0 or p.stdout or p.stderr:
            raise AssertionError((backend, p.returncode, p.stdout[:200], p.stderr[:200]))
    print("GUI GPU GLFW/OpenGL pure-Zincar app host-stub link/run:", "PASS")


def errors(work):
    f = work / "bad.zcr"
    decl = 'extern "C" fn imp(x: i64) i64; '
    entry = 'export "C" fn entry() i64 '
    good = entry + '{ return 1; }'
    cases = [
        ('extern "C" fn imp(x: void) i64; ' + good, b"Unknown type"),
        ('export "C" fn entry() void { return 1; }', b"void C export cannot return a value"),
        ('extern "C" fn imp() void; ' + entry + '{ unsafe { return 1 + imp(); } }',
         b"void C function does not produce a value"),
        ('extern "C" fn imp<T>(x: T) T; ' + good, b"C ABI declarations cannot be generic"),
        ('export "C" fn entry<T>(x: T) T { return x; }', b"C ABI declarations cannot be generic"),
        ('extern "C" fn imp(x) i64; ' + good, b"explicit fixed-width integer or borrowed pointer parameters"),
        ('extern "C" fn imp(x: *i64) i64; ' + good, b"requires unsafe fn"),
        ('extern "C" fn imp(x: []u8) i64; ' + good, b"explicit fixed-width integer or borrowed pointer parameters"),
        ('extern "C" fn imp(x: bool) i64; ' + good, b"explicit fixed-width integer or borrowed pointer parameters"),
        ('extern "C" fn imp(); ' + good, b"explicit fixed-width integer or void result"),
        ('extern "C" fn imp() i64 {} ' + good, b"external C declaration has no body"),
        ('export "C" fn entry() { return 0; }', b"explicit fixed-width integer or void result"),
        ('extern "C++" fn imp() i64; ' + good, b"expected the C ABI string"),
        ('extern "C" fn _start() i64; ' + good, b"reserved C ABI name"),
        (decl + 'fn imp(x) { return 1; } ' + good, b"duplicate definition"),
        (decl + 'fn main() { return 0; }', b"C host owns main"),
        (decl, b"at least one export"),
        (entry + '{}', b"C export may not fall through"),
        (entry + '{ return; }', b"C export must return a fixed-width integer expression"),
        (entry + '{ unsafe { return "test"; } }', b"C export must return a fixed-width integer expression"),
        (decl + entry + '{ unsafe { return imp(); } }', b"requires 1 arguments"),
        (decl + entry + '{ unsafe { return imp("no"); } }', b"C call requires fixed-width integer arguments"),
        (decl + entry + '{ unsafe { return imp(alloc(8)); } }', b"C call requires fixed-width integer arguments"),
    ]
    for source, message in cases:
        f.write_text(source)
        run(work, [DRIVER, "emit-c-abi", f], reject=True, message=message)
    # Checked calls are rejected by the general safety checker before the
    # hosted emitter. Raw still requires an explicit unsafe scope for FFI.
    f.write_text(decl + entry + '{ return imp(2); }')
    for backend in ("native", "llvm"):
        command = [DRIVER, "emit-c-abi", f, "--backend=" + backend]
        for mode in ([], ["--safe"]):
            run(work, [*command, *mode], reject=True,
                message=b"calling an unsafe function requires an unsafe context")
        run(work, [*command, "--raw"], reject=True,
            message=b"external C calls require unsafe")
    f.write_text(good)
    run(work, [DRIVER, "check", f], reject=True, message=b"require emit-c-abi")
    run(work, [DRIVER, "emit-elf-asm", f], reject=True, message=b"require emit-c-abi")
    for flag in ["--target=macos-x86_64", "--stack=auto", "--stack-guard"]:
        run(work, [DRIVER, "emit-c-abi", f, flag], reject=True, message=b"emit-c-abi needs")
    print("C declarations, calls and unsupported modes: PASS")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emit-only", action="store_true", help="cross-emit Linux output without linking or running it")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="zincar-c-abi-") as d:
        work = Path(d)
        hosted_emit(work)
        hosted_aliases(work)
        if args.emit_only:
            pointer_emit(work, "native", False)
            pointer_emit(work, "llvm", False)
            ffi_out_emit(work, "native", False)
            ffi_out_emit(work, "llvm", False)
            float_bridge(work, False, True)
            for backend in ("native", "llvm"):
                emitted = run(work, [DRIVER, "emit-c-abi", SRC / "ffi_smoke.zcr", "--safe",
                                     "--backend=" + backend])
                assert b"icall" in emitted and b"z_greeting" in emitted, backend
            for backend in ("native", "llvm"):
                emitted = emit_named(work, [DRIVER, "emit-c-abi"], MODULES / "named.zcr",
                                     backend, False, "--target=linux-x86_64")
                assert b"mod.left.value" in emitted and b"mod.right.value" in emitted, backend
                emitted = emit_named(work, [DRIVER, "emit-c-abi"], MODULES / "ffi_entry.zcr",
                                     backend, False, "--target=linux-x86_64")
                assert b"mod.ffi_shared.c_mod_add" not in emitted and b"c_mod_add" in emitted, backend
            gui_gpu_backend(work, True)
            for backend in ("native", "llvm"):
                emitted = run(work, [DRIVER, "emit-c-abi", SRC / "cstructs.zcr", "--safe",
                                     "--backend=" + backend])
                assert b"z_size_complex" in emitted and b"c_fill_complex" in emitted, backend
                emitted = run(work, [DRIVER, "emit-c-abi", SRC / "aggregates.zcr", "--safe",
                                     "--backend=" + backend])
                assert b"z_make_rect" in emitted and b"c_make_rect" in emitted, backend
                emitted = run(work, [DRIVER, "emit-c-abi", SRC / "extended.zcr", "--safe",
                                     "--backend=" + backend])
                assert b"z_enum" in emitted and b"c_var_sum" in emitted, backend
            raise SystemExit(0)
        check_ordinary_and_errors(work, [DRIVER, "build"], [DRIVER, "emit-c-abi"], MODULES,
                                  target_flag="--target=linux-x86_64")
        run(work, ["as", "--64", SRC / "entry_align.S", "-o", "entry_align.o"])
        (work / "incomplete.c").write_text("int main(void) { return 0; }\n")
        for stem, source in [("host", SRC / "host.c"), ("incomplete", work / "incomplete.c")]:
            run(work, [CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                       "-c", source, "-o", stem + ".o"])
        for backend in ("native", "llvm"):
            for opt in (False, True):
                linked(work, backend, opt)
                scalar_linked(work, backend, opt)
                pointer_linked(work, backend, opt)
                fncast_linked(work, backend, opt)
                cstruct_linked(work, backend, opt)
                aggregates_linked(work, backend, opt)
                extended_linked(work, backend, opt)
                named_imports_linked(work, backend, opt)
                ffi_modules_linked(work, backend, opt)
                ffi_smoke_linked(work, backend, opt)
                ffi_out_linked(work, backend, opt)
        errors(work)
        pointer_errors(work)
        cstruct_errors(work)
        ffi_errors(work)
        ffi_out_errors(work)
        ffi_module_errors(work)
        hosted_app_linked(work)
        gui_gpu_backend(work, False)
        float_bridge(work, False)
        float_bridge(work, True)
        native_float_symbol(work)
        float_errors(work)
