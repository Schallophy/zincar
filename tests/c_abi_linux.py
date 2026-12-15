"""Exercise Linux x86-64 C interop, or only cross-emit on a supported host."""
import argparse
from pathlib import Path
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "bin/zincar"
SRC = ROOT / "tests/fixtures/c-abi"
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
        run(work, [*args, "--target=macos-aarch64"], reject=True, message=b"emit-c-abi needs")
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


def errors(work):
    f = work / "bad.zcr"
    decl = 'extern "C" fn imp(x: i64) i64; '
    entry = 'export "C" fn entry() i64 '
    good = entry + '{ return 1; }'
    cases = [
        ('extern "C" fn imp<T>(x: T) T; ' + good, b"C ABI declarations cannot be generic"),
        ('export "C" fn entry<T>(x: T) T { return x; }', b"C ABI declarations cannot be generic"),
        ('extern "C" fn imp(x) i64; ' + good, b"explicit i64 parameters"),
        ('extern "C" fn imp(x: *i64) i64; ' + good, b"explicit i64 parameters"),
        ('extern "C" fn imp(x: []u8) i64; ' + good, b"explicit i64 parameters"),
        ('extern "C" fn imp(x: bool) i64; ' + good, b"explicit i64 parameters"),
        ('extern "C" fn imp(x: u64) i64; ' + good, b"explicit i64 parameters"),
        ('extern "C" fn imp(); ' + good, b"explicit i64 result"),
        ('extern "C" fn imp() i64 {} ' + good, b"external C declaration has no body"),
        ('export "C" fn entry() i32 { return 0; }', b"explicit i64 result"),
        ('export "C" fn entry() { return 0; }', b"explicit i64 result"),
        ('export "C" fn entry(a: u8) i64 { return 1; }', b"explicit i64 parameters"),
        ('extern "C++" fn imp() i64; ' + good, b"expected the C ABI string"),
        ('extern "C" fn _start() i64; ' + good, b"reserved C ABI name"),
        (decl + 'fn imp(x) { return 1; } ' + good, b"duplicate definition"),
        (decl + 'fn main() { return 0; }', b"C host owns main"),
        (decl, b"at least one export"),
        (entry + '{}', b"C export may not fall through"),
        (entry + '{ return; }', b"C export must return an i64 expression"),
        (entry + '{ unsafe { return "test"; } }', b"C export must return an i64 expression"),
        (decl + entry + '{ return imp(2); }', b"external C calls require unsafe"),
        (decl + entry + '{ unsafe { return imp(); } }', b"requires 1 arguments"),
        (decl + entry + '{ unsafe { return imp("no"); } }', b"C call requires i64 arguments"),
        (decl + entry + '{ unsafe { return imp(alloc(8)); } }', b"C call requires i64 arguments"),
    ]
    for source, message in cases:
        f.write_text(source)
        run(work, [DRIVER, "emit-c-abi", f], reject=True, message=message)
    f.write_text(good)
    run(work, [DRIVER, "check", f], reject=True, message=b"require emit-c-abi")
    run(work, [DRIVER, "emit-elf-asm", f], reject=True, message=b"require emit-c-abi")
    for flag in ["--target=windows-x86_64", "--target=macos-aarch64", "--stack=auto", "--stack-guard"]:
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
            raise SystemExit(0)
        run(work, ["as", "--64", SRC / "entry_align.S", "-o", "entry_align.o"])
        (work / "incomplete.c").write_text("int main(void) { return 0; }\n")
        for stem, source in [("host", SRC / "host.c"), ("incomplete", work / "incomplete.c")]:
            run(work, [CC, "-std=c11", "-Wall", "-Wextra", "-Werror", "-O2",
                       "-c", source, "-o", stem + ".o"])
        for backend in ("native", "llvm"):
            for opt in (False, True):
                linked(work, backend, opt)
        errors(work)
