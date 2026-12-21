#!/usr/bin/env python3
"""Deterministic randomized differential tests for the C -> Zincar translator.

Each case generates a self-contained C99 program using the supported C subset,
compiles it with the pinned Clang reference compiler, translates it with
zincartr, compiles the generated module with the Zincar compiler, and compares
the 64-bit checksum printed by both programs.

The generator avoids C undefined behavior on the target: unsigned arithmetic
wraps, narrow values are cast at each step, signed arithmetic uses explicit
unsigned wrapping casts (two's-complement target), division divisors are
nonzero, and shift counts are masked to the operand width. The random mix
covers integer promotions/truncation, unsigned/signed operations, pointer
arithmetic, arrays, structs, small memcpy/memset/memcmp, switch, loops with
continue/break, short-circuit evaluation, conditional/comma operators and
side-effecting helpers.
"""

import argparse
import os
import random
import shutil
import subprocess
import sys
import tempfile

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
ZTR = os.environ.get("ZTR", os.path.join(ROOT, ".build/translate/zincartr"))
ZINCAR = os.environ.get("ZINCAR", os.path.join(ROOT, "bin/zincar"))
CLANG = os.environ.get("CLANG", "/usr/bin/clang-18")

UTYPES = [("uint8_t", 8), ("uint16_t", 16), ("uint32_t", 32), ("uint64_t", 64)]
STYPES = [("int8_t", 8), ("int16_t", 16), ("int32_t", 32), ("int64_t", 64)]


def utext(ty, v):
    if ty == "uint8_t":
        return "((uint8_t)%du)" % (v & 0xFF)
    if ty == "uint16_t":
        return "((uint16_t)%du)" % (v & 0xFFFF)
    if ty == "uint32_t":
        return "((uint32_t)%du)" % (v & 0xFFFFFFFF)
    return "((uint64_t)%dull)" % (v & 0xFFFFFFFFFFFFFFFF)


def stext(ty, v):
    if ty == "int8_t":
        return "((int8_t)%d)" % (v & 0xFF if v >= 0 else v)
    if ty == "int16_t":
        return "((int16_t)%d)" % v
    if ty == "int32_t":
        return "((int32_t)%d)" % v
    return "((int64_t)%dll)" % v


def umax(ty):
    return {"uint8_t": 0xFF, "uint16_t": 0xFFFF,
            "uint32_t": 0xFFFFFFFF, "uint64_t": 0xFFFFFFFFFFFFFFFF}[ty]


def ucast(ty, expr):
    return "((%s)(%s))" % (ty, expr)


def scast(ty, expr):
    return "((%s)(%s))" % (ty, expr)


class Gen:
    def __init__(self, seed):
        self.r = random.Random(seed)
        self.u_locals = {}
        self.s_locals = {}
        self.extra_exprs = []

    def uvars(self, ty):
        return self.u_locals.get(ty, [])

    def svars(self, ty):
        return self.s_locals.get(ty, [])

    def gen_u_atom(self, ty):
        vs = self.uvars(ty)
        if vs and self.r.random() < 0.8:
            return self.r.choice(vs)
        if ty == "uint64_t" and self.r.random() < 0.5:
            return utext(ty, self.r.getrandbits(63))
        return utext(ty, self.r.randrange(0, min(umax(ty) + 1, 1 << 31)))

    def gen_u(self, ty, depth):
        if depth <= 0 or self.r.random() < 0.3:
            return self.gen_u_atom(ty)
        kind = self.r.randrange(10)
        w = dict(UTYPES)[ty]
        if kind <= 2:
            a = self.gen_u(ty, depth - 1)
            b = self.gen_u(ty, depth - 1)
            op = self.r.choice(["+", "-", "*", "&", "|", "^"])
            return ucast(ty, "(%s %s %s)" % (a, op, b))
        if kind == 3:
            a = self.gen_u(ty, depth - 1)
            b = self.gen_u(ty, depth - 1)
            op = self.r.choice(["/", "%"])
            return ucast(ty, "((%s) %s (((%s) | 1u)))" % (a, op, b))
        if kind == 4:
            a = self.gen_u(ty, depth - 1)
            sh = self.r.randrange(0, w)
            return ucast(ty, "(%s << %d)" % (a, sh))
        if kind == 5:
            a = self.gen_u(ty, depth - 1)
            b = self.gen_u(ty, depth - 1)
            sh = self.r.randrange(0, w)
            return ucast(ty, "(%s >> %d)" % (a, sh))
        if kind == 6:
            a = self.gen_u(ty, depth - 1)
            b = self.gen_u("uint32_t", depth - 1) if ty != "uint32_t" else self.gen_u(ty, depth - 1)
            return ucast(ty, "(%s >> ((uint32_t)(%s) & %d))" % (a, b, w - 1))
        if kind == 7:
            a = self.gen_u(ty, depth - 1)
            b = self.gen_u(ty, depth - 1)
            op = self.r.choice(["<", "<=", ">", ">=", "==", "!="])
            return ucast(ty, "(%s %s %s)" % (a, op, b))
        if kind == 8:
            a = self.gen_u(ty, depth - 1)
            return ucast(ty, "(~(%s))" % a)
        if kind == 9:
            a = self.gen_u(ty, depth - 1)
            b = self.gen_u(ty, depth - 1)
            c = self.gen_u(ty, depth - 1)
            return "(%s ? %s : %s)" % (self.gen_condition(depth - 1), a, b)
        return self.gen_u_atom(ty)

    def gen_s(self, ty, depth):
        if depth <= 0 or self.r.random() < 0.35:
            vs = self.svars(ty)
            if vs and self.r.random() < 0.8:
                return self.r.choice(vs)
            return stext(ty, self.r.choice([-1, 0, 1, 3, -5, 7, 17, -31, 100]))
        w = dict(STYPES)[ty]
        uty = "uint%d_t" % w
        kind = self.r.randrange(8)
        if kind <= 2:
            a = self.gen_s(ty, depth - 1)
            b = self.gen_s(ty, depth - 1)
            op = self.r.choice(["+", "-", "*"])
            return scast(ty, ucast(uty, "(%s) %s (%s)" % (ucast(uty, a), op, ucast(uty, b))))
        if kind == 3:
            a = self.gen_s(ty, depth - 1)
            b = self.gen_s(ty, depth - 1)
            op = self.r.choice(["/", "%"])
            return scast(ty, "((%s) %s (((int64_t)(%s) & 7) + 1))" % (a, op, b))
        if kind == 4:
            a = self.gen_s(ty, depth - 1)
            sh = self.r.randrange(0, w)
            return scast(ty, ucast(uty, "(%s << %d)" % (ucast(uty, a), sh)))
        if kind == 5:
            a = self.gen_s(ty, depth - 1)
            sh = self.r.randrange(0, w)
            return scast(ty, "((%s) >> %d)" % (a, sh))
        if kind == 6:
            a = self.gen_s(ty, depth - 1)
            b = self.gen_s(ty, depth - 1)
            op = self.r.choice(["<", "<=", ">", ">=", "==", "!="])
            return scast(ty, "(%s %s %s)" % (a, op, b))
        a = self.gen_s(ty, depth - 1)
        return scast(ty, "(-(%s))" % ucast(uty, a))

    def gen_condition(self, depth):
        kind = self.r.randrange(5)
        if kind == 0:
            ty = self.r.choice(["uint8_t", "uint16_t", "uint32_t", "uint64_t"])
            return "(%s %s %s)" % (self.gen_u(ty, max(depth, 1)), self.r.choice(["<", ">", "==", "!="]), self.gen_u(ty, max(depth - 1, 0)))
        if kind == 1:
            ty = self.r.choice(["int8_t", "int16_t", "int32_t", "int64_t"])
            return "(%s %s %s)" % (self.gen_s(ty, max(depth, 1)), self.r.choice(["<", ">", "!="]), self.gen_s(ty, max(depth - 1, 0)))
        if kind == 2:
            a = self.gen_u("uint32_t", max(depth - 1, 0))
            b = self.gen_u("uint32_t", max(depth - 1, 0))
            return "(((%s) & 1u) != 0 ? (%s & 3u) != 0 : (%s & 1u) == 0)" % (a, b, a)
        if kind == 3:
            return "((%s != 0) && (%s != 0))" % (self.gen_u("uint32_t", 1), self.gen_u("uint32_t", 1))
        return "(%s || %s)" % (self.gen_u("uint32_t", 1), self.gen_u("uint32_t", 1))

    def hash_stmt(self, expr):
        return "    acc = (acc ^ (uint64_t)(%s)) * 1099511628211ull;\n" % expr

    def gen_case(self, idx):
        r = self.r
        seed32 = r.getrandbits(32)
        seed64 = r.getrandbits(63)
        side_init = r.getrandbits(32)
        side_mul = r.randrange(3, 200, 2)
        consts = [r.randrange(1, 100000) for _ in range(8)]
        lines = []
        lines.append("// generated randomized differential case %d\n" % idx)
        lines.append("#include <stdint.h>\n#include <string.h>\n\n")
        lines.append("static uint32_t g32 = %du;\n" % seed32)
        lines.append("static uint64_t g64 = %dull;\n" % seed64)
        lines.append("static uint32_t side = %du;\n" % side_init)
        lines.append("static int32_t gs = %d;\n\n" % r.choice([-17, -3, 7, 42]))
        lines.append("static uint32_t bump(uint32_t v) {\n")
        lines.append("    side = side * %du + v;\n" % side_mul)
        lines.append("    return side;\n}\n\n")
        lines.append("static uint32_t mix32(uint32_t a, uint32_t b) {\n")
        lines.append("    uint32_t x = a ^ (b + %du);\n" % consts[0])
        lines.append("    return (x << 7) | (x >> 25);\n}\n\n")
        lines.append("struct Rec {\n    uint32_t a;\n    uint8_t b;\n    uint16_t c;\n    uint64_t d;\n    int32_t e;\n};\n\n")
        lines.append("uint64_t compute(void) {\n")
        lines.append("    uint64_t acc = %dull;\n" % (r.getrandbits(63) | 1))

        # Locals for expression generation.
        for ty, _ in UTYPES:
            self.u_locals[ty] = []
            for k in range(2):
                name = "u%d_%d" % (dict(UTYPES)[ty], k)
                val = r.getrandbits(min(dict(UTYPES)[ty], 31)) if ty != "uint64_t" else r.getrandbits(48)
                lines.append("    %s %s = %s;\n" % (ty, name, utext(ty, val)))
                self.u_locals[ty].append(name)
        for ty, _ in STYPES:
            self.s_locals[ty] = []
            for k in range(2):
                name = "s%d_%d" % (dict(STYPES)[ty], k)
                val = r.choice([-1, 0, 1, -5, 7, 13, -29, 64])
                lines.append("    %s %s = %s;\n" % (ty, name, stext(ty, val)))
                self.s_locals[ty].append(name)

        # Pure expression mix across widths and signs.
        for _ in range(10):
            kind = r.randrange(5)
            if kind == 0:
                ty = r.choice([u[0] for u in UTYPES])
                lines.append(self.hash_stmt(self.gen_u(ty, r.randrange(1, 4))))
            elif kind == 1:
                ty = r.choice([s[0] for s in STYPES])
                lines.append(self.hash_stmt(self.gen_s(ty, r.randrange(1, 3))))
            elif kind == 2:
                ty = r.choice([u[0] for u in UTYPES])
                lines.append(self.hash_stmt("(%s) %s (%s)" % (self.gen_u(ty, 2), r.choice(["*", "^", "+"]), self.gen_u(ty, 2))))
            elif kind == 3:
                lines.append(self.hash_stmt("(%s) ? 1 : 0" % self.gen_condition(2)))
            else:
                lines.append(self.hash_stmt("((uint32_t)(%s) + (uint32_t)(%s))" % (self.gen_u("uint32_t", 2), self.gen_u("uint8_t", 2))))

        # Truncation / promotion / conversion checks.
        for _ in range(4):
            ty = r.choice([u[0] for u in UTYPES])
            sty = r.choice([s[0] for s in STYPES])
            lines.append("    {\n")
            lines.append("        %s tv = (%s)(%s);\n" % (ty, ty, self.gen_u("uint64_t", 2)))
            lines.append("        %s sv = (%s)(%s);\n" % (sty, sty, self.gen_u("uint64_t", 2)))
            lines.append("        acc = (acc ^ (uint64_t)tv ^ ((uint64_t)sv << 17)) * 1099511628211ull;\n")
            lines.append("        acc ^= (uint64_t)(int64_t)(tv ^ (uint64_t)(int32_t)sv);\n")
            lines.append("    }\n")

        # Short-circuit and side effects (including assignments and comma).
        lines.append("    {\n")
        lines.append("        uint32_t before = side;\n")
        lines.append("        int r1 = ((side > %du) && (bump(%du) != 0));\n" % (r.getrandbits(31), consts[1]))
        lines.append("        uint32_t after1 = side;\n")
        lines.append("        int r2 = ((before & 1u) == 0u) || (bump(%du) > 0u);\n" % consts[2])
        lines.append("        uint32_t after2 = side;\n")
        lines.append("        uint32_t x = before;\n")
        lines.append("        int r3 = (x != 0) && ((x = 5u), 1);\n")
        lines.append("        int r4 = (x == 5u) && ((x = 11u), 0);\n")
        lines.append("        acc = (acc ^ (uint64_t)r1 ^ ((uint64_t)r2 << 3) ^ ((uint64_t)r3 << 7) ^ ((uint64_t)r4 << 11)) * 1099511628211ull;\n")
        lines.append("        acc ^= (uint64_t)before ^ ((uint64_t)after1 << 16) ^ ((uint64_t)after2 << 32) ^ ((uint64_t)x << 48);\n")
        lines.append("        uint32_t tval = (%s ? bump(%du) : bump(%du));\n" % (self.gen_condition(1), consts[3], consts[4]))
        lines.append("        acc = (acc ^ (uint64_t)tval) * 1099511628211ull;\n")
        lines.append("        uint32_t vb = side;\n")
        lines.append("        (%s ? bump(%du) : bump(%du));\n" % (self.gen_condition(1), consts[3], consts[4]))
        lines.append("        acc = (acc ^ (uint64_t)side ^ ((uint64_t)vb << 21)) * 1099511628211ull;\n")
        lines.append("        uint32_t ai = 0;\n")
        lines.append("        uint32_t aarr[4] = {3u, 5u, 7u, 11u};\n")
        lines.append("        &aarr[ai++];\n")
        lines.append("        acc ^= ((uint64_t)ai << 43) ^ (uint64_t)aarr[ai & 3u];\n")
        lines.append("    }\n")

        # Local scalar memcpy / memset / memcmp with unaligned offsets and widths.
        lines.append("    {\n")
        lines.append("        uint8_t mb[32];\n")
        lines.append("        for (uint32_t i = 0; i < 32; i++) mb[i] = (uint8_t)((i * %du + %du) ^ (i >> 1));\n" % (r.randrange(3, 200), r.getrandbits(8)))
        lines.append("        uint32_t m32 = 0; uint64_t m64 = 0; uint16_t m16 = 0; uint8_t m8 = 0;\n")
        lines.append("        memcpy(&m32, mb + %d, 4);\n" % r.randrange(0, 20))
        lines.append("        memcpy(&m64, mb + %d, 8);\n" % r.randrange(0, 17))
        lines.append("        memcpy(&m16, mb + %d, 2);\n" % r.randrange(0, 25))
        lines.append("        memcpy(&m8, mb + %d, 1);\n" % r.randrange(0, 30))
        lines.append("        memcpy(mb + %d, &m32, 4);\n" % r.randrange(0, 20))
        lines.append("        memcpy(mb + %d, &m64, 8);\n" % r.randrange(0, 17))
        lines.append("        acc = (acc ^ (uint64_t)m32 ^ ((uint64_t)m64 << 9) ^ ((uint64_t)m16 << 41) ^ ((uint64_t)m8 << 53)) * 1099511628211ull;\n")
        lines.append("        uint32_t v32 = 0;\n")
        lines.append("        void *vr = memcpy(&v32, mb + %d, 4);\n" % r.randrange(0, 20))
        lines.append("        acc = (acc ^ (uint64_t)v32 ^ (uint64_t)(vr == (void *)&v32)) * 1099511628211ull;\n")
        lines.append("        memset(mb + %d, %du, %d);\n" % (r.randrange(0, 12), r.getrandbits(8), r.randrange(1, 6)))
        # C specifies only memcmp's sign, not a byte delta or unit magnitude.
        lines.append("        int cmp = memcmp(mb + 1, mb + 20, 5);\n")
        lines.append("        acc ^= (uint64_t)((cmp > 0) - (cmp < 0));\n")
        lines.append("    }\n")

        # Loops, arrays, pointers, pointer arithmetic and compound assignment.
        n = r.randrange(6, 13)
        lines.append("    {\n")
        lines.append("        uint32_t arr[16];\n")
        lines.append("        for (uint32_t i = 0; i < %d; i++) arr[i] = (i * %du) ^ %du;\n" % (n, r.randrange(1, 1000), r.getrandbits(16)))
        lines.append("        uint32_t *p = arr;\n")
        lines.append("        uint32_t *q = arr + %d;\n" % n)
        lines.append("        uint32_t sum = 0;\n")
        lines.append("        for (uint32_t i = 0; i < %d; i++) {\n" % n)
        lines.append("            if ((i %% 3u) == %du) { continue; }\n" % r.randrange(0, 3))
        lines.append("            p[i] += (uint32_t)(i * %du + 1u);\n" % r.randrange(1, 50))
        lines.append("            sum += p[i];\n")
        lines.append("        }\n")
        lines.append("        uint32_t *mid = arr + %d;\n" % n)
        lines.append("        sum += *(mid - 1);\n")
        lines.append("        mid--;\n")
        lines.append("        sum += *mid;\n")
        lines.append("        uint32_t pd = (uint32_t)(q - arr);\n")
        lines.append("        if (pd < 0) { sum += 1u; }\n")
        lines.append("        uint32_t cnt = 0;\n")
        lines.append("        do {\n")
        lines.append("            cnt++;\n")
        lines.append("            if ((cnt & 1u) == 0u) { continue; }\n")
        lines.append("            sum ^= p[cnt %% %du];\n" % n)
        lines.append("        } while (cnt < %du);\n" % r.randrange(3, 9))
        lines.append("        acc = (acc ^ (uint64_t)sum ^ ((uint64_t)pd << 20)) * 1099511628211ull;\n")
        lines.append("    }\n")

        # Switch (every arm terminates, no fallthrough).
        lines.append("    {\n")
        lines.append("        uint32_t sv = (uint32_t)(%s);\n" % self.gen_u("uint32_t", 2))
        lines.append("        uint32_t out = 0;\n")
        lines.append("        switch (sv & 7u) {\n")
        for c in range(5):
            lines.append("        case %d: out = sv * %du + %du; break;\n" % (c, r.randrange(1, 40), consts[5]))
        lines.append("        default: out = sv ^ %du; break;\n" % consts[6])
        lines.append("        }\n")
        lines.append("        uint32_t high = (sv & 1u) ? 0xFFFFFFFFu : ((sv & 2u) ? 0x80000000u : ((sv & 4u) ? 0u : sv));\n")
        lines.append("        switch (high) {\n")
        lines.append("        case 0xFFFFFFFFu: out += 17u; break;\n")
        lines.append("        case 0x80000000u: out += 29u; break;\n")
        lines.append("        case 0u: out += 41u; break;\n")
        lines.append("        default: out += high; break;\n")
        lines.append("        }\n")
        lines.append("        uint64_t high64 = (sv & 1u) ? 0xFFFFFFFFFFFFFFFFull : ((sv & 2u) ? 0x8000000000000000ull : 0ull);\n")
        lines.append("        switch (high64) {\n")
        lines.append("        case 0xFFFFFFFFFFFFFFFFull: out ^= 7u; break;\n")
        lines.append("        case 0x8000000000000000ull: out ^= 13u; break;\n")
        lines.append("        case 0ull: out ^= 23u; break;\n")
        lines.append("        default: out ^= 31u; break;\n")
        lines.append("        }\n")
        lines.append("        acc = (acc ^ (uint64_t)out) * 1099511628211ull;\n")
        lines.append("    }\n")

        # Structs, field layout and pointer member access.
        lines.append("    {\n")
        lines.append("        struct Rec rec;\n")
        lines.append("        rec.a = %du; rec.b = %du; rec.c = %du; rec.d = %dull; rec.e = %d;\n" % (
            r.getrandbits(32), r.getrandbits(8), r.getrandbits(16), r.getrandbits(63), r.choice([-100, -7, 5, 99])))
        lines.append("        struct Rec *pr = &rec;\n")
        lines.append("        pr->a += %du;\n" % consts[7])
        lines.append("        pr->b ^= %du;\n" % r.getrandbits(8))
        lines.append("        pr->e += %d;\n" % r.choice([-9, -2, 4, 15]))
        lines.append("        uint8_t *raw = (uint8_t *)pr;\n")
        lines.append("        uint32_t off = (uint32_t)(uintptr_t)raw & 7u;\n")
        lines.append("        acc = (acc ^ (uint64_t)rec.a ^ ((uint64_t)rec.b << 8) ^ ((uint64_t)rec.c << 24) ^ ((uint64_t)rec.d << 33) ^ ((uint64_t)(uint32_t)rec.e << 50) ^ (uint64_t)sizeof(struct Rec)) * 1099511628211ull;\n")
        lines.append("        acc ^= (uint64_t)off;\n")
        lines.append("    }\n")

        # Calls combining globals and helper functions.
        lines.append("    {\n")
        lines.append("        g32 = mix32(g32, %du);\n" % consts[1])
        lines.append("        g64 = g64 * %dull + g32;\n" % consts[2])
        lines.append("        gs = (int32_t)((uint32_t)gs * 3u + g32);\n")
        lines.append("        acc = (acc ^ (uint64_t)g32 ^ (g64 << 7) ^ (uint64_t)(int64_t)gs) * 1099511628211ull;\n")
        lines.append("    }\n")

        lines.append("    acc ^= (acc >> 29);\n")
        lines.append("    return acc & 0x7fffffffffffffffULL;\n")
        lines.append("}\n")
        return "".join(lines)


def run_case(idx, seed, keep_dir):
    g = Gen(seed * 1000003 + idx * 7919 + 17)
    src = g.gen_case(idx)
    # Remove the artificial invalid pointer-difference line; keep the rest.
    tmp = tempfile.mkdtemp(prefix="ztr-rand-")
    try:
        cfile = os.path.join(tmp, "gen.c")
        with open(cfile, "w") as f:
            f.write(src)
        refmain = os.path.join(tmp, "refmain.c")
        with open(refmain, "w") as f:
            f.write("#include <stdio.h>\n#include <stdint.h>\n")
            f.write("extern uint64_t compute(void);\n")
            f.write("int main(void) { printf(\"%lld\\n\", (long long)compute()); return 0; }\n")
        ref = os.path.join(tmp, "ref")
        p = subprocess.run([CLANG, "-std=c99", "--target=x86_64-unknown-linux-gnu", "-O0",
                            "-fwrapv", cfile, refmain, "-o", ref],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if p.returncode != 0:
            return False, "reference C compile failed:\n" + p.stdout[-3000:]
        rp = subprocess.run([ref], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if rp.returncode != 0:
            return False, "reference C exited %d" % rp.returncode
        ref_out = rp.stdout.strip()

        mod = os.path.join(tmp, "tmod.zcr")
        p = subprocess.run([ZTR, cfile, "--entry", "compute", "--module", "tmod",
                            "--target", "x86_64-unknown-linux-gnu", "-o", mod],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if p.returncode != 0:
            return False, "conversion failed:\n" + p.stdout[-3000:]
        root = os.path.join(tmp, "root.zcr")
        with open(root, "w") as f:
            f.write('include "%s/rt/zcr.zcr";\n' % ROOT)
            f.write('use tmod\n')
            f.write("unsafe fn main() i64 {\n")
            f.write("    let v = tmod::compute();\n")
            f.write('    zcr_putn(v); zcr_print("\\n");\n')
            f.write("    return 0;\n}\n")
        zin = os.path.join(tmp, "zin")
        p = subprocess.run([ZINCAR, "build", root, "--target=linux-x86_64", "--opt",
                            "--module-source", mod, "-o", zin],
                           stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if p.returncode != 0:
            return False, "Zincar compile failed:\n" + p.stdout[-3000:]
        zp = subprocess.run([zin], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        if zp.returncode != 0:
            return False, "Zincar program exited %d" % zp.returncode
        zout = zp.stdout.strip()
        if zout != ref_out:
            if keep_dir is not None and keep_dir[0]:
                print("kept failing case directory: " + tmp)
                keep_dir[0] = False
            return False, "checksum mismatch: C=%s Zincar=%s" % (ref_out, zout)
        return True, "ok C=%s" % ref_out
    finally:
        if keep_dir is None:
            shutil.rmtree(tmp, ignore_errors=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seed", type=int, default=int(os.environ.get("ZTR_RANDOM_SEED", "20261219")))
    ap.add_argument("--count", type=int, default=int(os.environ.get("ZTR_RANDOM_CASES", "8")))
    ap.add_argument("--keep", action="store_true")
    args = ap.parse_args()
    if not os.path.exists(ZTR):
        print("FAIL random_diff: translator not built: %s" % ZTR)
        return 1
    keep_dir = [True] if args.keep else None
    failed = 0
    for i in range(args.count):
        ok, msg = run_case(i, args.seed, keep_dir)
        if ok:
            print("PASS random_diff[%d] seed=%d %s" % (i, args.seed, msg))
        else:
            if args.keep:
                # keep temporary directory on any failure, not just checksum mismatch
                pass
            print("FAIL random_diff[%d] seed=%d: %s" % (i, args.seed, msg))
            failed += 1
    print("random differential tests: %d passed, %d failed" % (args.count - failed, failed))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
