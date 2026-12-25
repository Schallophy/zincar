"""Linux x86-64 opt-in interoperability gate; requires Clang or GNU as, plus readelf and ld."""
import argparse
import pathlib
import re
import subprocess
import sys
import sys
import tempfile


def run(args, cwd, expected=0):
    p = subprocess.run(args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    if p.returncode != expected:
        raise AssertionError(f"{args!r}: wanted {expected}, got {p.returncode}: {p.stderr!r}")
    return p


def executable(path, payload):
    path.write_bytes(payload)
    path.chmod(0o755)


def verify(compiler, assembler, asm_driver, linker, readelf, root):
    with tempfile.TemporaryDirectory(prefix="zincar-elf-asm-") as tmp:
        work = pathlib.Path(tmp)
        target = "--target=linux-x86_64"
        for name in ("external.s", "companion.s", "compute.zcr"):
            (work / name).write_bytes((root / name).read_bytes())
        (work / "compute.s").write_bytes(run(
            [compiler, "compute.zcr", target, "--emit=elf-asm"], work).stdout)

        for name, companion, status, output in (
            ("compute", False, 42, b""),
            ("external", True, 37, b"ELF\n"),
        ):
            source = f"{name}.s"
            native_args = [assembler, source, target]
            sources = [source]
            if companion:
                missing = run(native_args, work, expected=1)
                assert not missing.stdout, "unresolved native link produced a partial image"
                assert b"elf_fixture_step" in missing.stderr, missing.stderr
                native_args.append("--source=companion.s")
                sources.append("companion.s")
            executable(work / "native", run(native_args, work).stdout)

            objects = []
            for asm in sources:
                obj = f"{asm}.o"
                run([*asm_driver, asm, "-o", obj], work)
                objects.append(obj)
            if companion:
                symbols = run([readelf, "--wide", "--symbols", objects[0]], work).stdout
                assert re.search(rb"\bUND\s+elf_fixture_step\b", symbols), symbols
                reloc = run([readelf, "--wide", "--relocs", objects[0]], work).stdout
                assert b"elf_fixture_step" in reloc, reloc
            run([linker, "-static", "-e", "_start", "-o", "system", *objects], work)
            for image in ("native", "system"):
                p = run([str(work / image)], work, expected=status)
                assert (p.stdout, p.stderr) == (output, b""), (name, image, p)
            print(f"Linux ELF shared assembly: {name}: native and external exit {status}")


def verify_imul(assembler, asm_driver, objcopy, root):
    ref = pathlib.Path(__file__).resolve().parents[1] / "asm0/zincaras.py"
    expected = bytes.fromhex("""
        48 0f af c3 4d 0f af c1
        48 6b c3 7f 4d 6b ca 80
        49 69 c3 80 00 00 00 4c 69 e0 7f ff ff ff
        4d 69 fe ff ff ff 7f 49 69 d0 00 00 00 80
        48 6b fe 7f c3
    """)
    rejected = (
        ("imul rax", "requires 2 or 3 operands"),
        ("imul rax, rbx, 1, 2", "requires 2 or 3 operands"),
        ("imul rax,, rbx, 1", "operand is empty"),
        ("imul rax, rbx, 1,", "operand is empty"),
        ("imul eax, rbx, 1", "requires reg64, reg64"),
        ("imul rax, ebx, 1", "requires reg64, reg64"),
        ("imul rax, [rbx], 1", "requires reg64, reg64"),
        ("imul rax, rbx, rcx", "must be an integer literal"),
        ("imul rax, rbx, _start", "must be an integer literal"),
        ("imul rax, rbx, 0x", "must be an integer literal"),
        ("imul rax, rbx, 2147483648", "out of signed 32-bit range"),
        ("imul rax, rbx, -2147483649", "out of signed 32-bit range"),
        ("imul rax, rbx, 18446744073709551617", "out of signed 32-bit range"),
    )
    with tempfile.TemporaryDirectory(prefix="zincar-imul-") as tmp:
        work = pathlib.Path(tmp)
        for name in ("imul-encodings.s", "imul-run.s"):
            listing = root / name
            reference = work / "reference"
            native = run([assembler, str(listing)], work)
            run([sys.executable, "-I", "-B", str(ref), str(listing), "-o", str(reference)], work)
            image = native.stdout
            assert not native.stderr and image == reference.read_bytes(), name
            if name == "imul-encodings.s":
                assert image[:4] == b"\x7fELF" and image[120:] == expected, image[120:].hex()
                (work / "system.s").write_bytes(b".intel_syntax noprefix\n" + listing.read_bytes())
                run([*asm_driver, "system.s", "-o", "system.o"], work)
                run([objcopy, "--dump-section", ".text=system.text", "system.o"], work)
                assert (work / "system.text").read_bytes() == expected
                # The bundled assemblers also accept explicit unary plus,
                # which GNU as accepts but Clang's Intel parser does not.
                (work / "plus.s").write_bytes(listing.read_bytes().replace(b"rsi, 0x7f", b"rsi, +0x7f"))
                assert run([assembler, "plus.s"], work).stdout == image
                run([sys.executable, "-I", "-B", str(ref), "plus.s", "-o", str(reference)], work)
                assert reference.read_bytes() == image
            else:
                executable(work / "native", image)
                p = run([str(work / "native")], work, expected=42)
                assert not p.stdout and not p.stderr
        for text, diagnostic in rejected:
            (work / "bad.s").write_text(".text\n_start:\n    " + text + "\n", encoding="ascii")
            p = run([assembler, "bad.s"], work, expected=1)
            q = run([sys.executable, "-I", "-B", str(ref), "bad.s", "-o", "unexpected"], work, expected=1)
            assert not p.stdout and not q.stdout and not (work / "unexpected").exists(), text
            assert p.stderr == q.stderr and diagnostic.encode("ascii") in p.stderr, (text, p.stderr, q.stderr)
    print(f"Linux x86 imul: exact native/Python/system bytes, native arithmetic and {len(rejected)} rejections")


def verify_compiler_imul(compiler, assembler, asm_driver, linker, root):
    with tempfile.TemporaryDirectory(prefix="zincar-imul-compiler-") as tmp:
        work = pathlib.Path(tmp)
        name = "imul-compiler.zcr"
        (work / name).write_bytes((root / name).read_bytes())
        target = "--target=linux-x86_64"
        ordinary = [b"imul rax, rcx"] * 5
        optimized = [b"imul rax, rax, -2147483648", b"imul rax, rax, 2147483647"] + ordinary[:3]
        for opts, expected in ((["--no-opt"], ordinary), (["--opt"], optimized)):
            args = [compiler, name, target, "--no-inline", "--no-regalloc", *opts]
            for form, emit in (("legacy.cas", []), ("standard.s", ["--emit=elf-asm"])):
                listing = run([*args, *emit], work).stdout
                assert [line.strip() for line in listing.splitlines()
                        if line.lstrip().startswith(b"imul ")] == expected, listing
                (work / form).write_bytes(listing)
            legacy = run([assembler, "legacy.cas", target], work).stdout
            native = run([assembler, "standard.s", target], work).stdout
            assert legacy == native, "standard and legacy compiler output yield different ELF images"
            executable(work / "native", native)
            run([*asm_driver, "standard.s", "-o", "system.o"], work)
            run([linker, "-static", "-e", "_start", "-o", "system", "system.o"], work)
            for image in ("native", "system"):
                proc = run([str(work / image)], work, expected=42)
                assert not proc.stdout and not proc.stderr
    print("Linux x86 imul: compiler honors signed imm32 bounds and both assembly paths run")


def verify_register_homes(compiler, assembler, asm_driver, linker, root):
    with tempfile.TemporaryDirectory(prefix="zincar-register-homes-") as tmp:
        work = pathlib.Path(tmp)
        name = "register-homes.zcr"
        (work / name).write_bytes((root / name).read_bytes())
        target = "--target=linux-x86_64"
        args = [compiler, name, target, "--emit=elf-asm", "--no-inline"]
        for mode, opts in (
            ("default", ["--no-opt"]),
            ("opt", ["--opt"]),
            ("no-regalloc", ["--opt", "--no-regalloc"]),
            ("guarded", ["--opt", "--stack-guard"]),
        ):
            listing = run([*args, *opts], work).stdout
            text = listing.split(b"pair_rotate:\n", 1)[1].split(b"seven:\n", 1)[0]
            saved = re.findall(rb"mov \[rbp-(\d+)\], (rbx|r1[2-5])\n", text)
            assert b"call step" in text
            if mode == "opt":
                assert saved, "the value crossing the call should have a callee-saved home"
                call = text.index(b"call step")
                for slot, register in saved:
                    spill = b"mov [rbp-" + slot + b"], " + register + b"\n"
                    restore = b"mov " + register + b", [rbp-" + slot + b"]\n"
                    assert text.index(spill) < call < text.index(restore)
            else:
                assert not saved, mode
            if mode == "guarded":
                no_regalloc = run([*args, *opts, "--no-regalloc"], work).stdout
                assert listing == no_regalloc, "the stack guard must keep ownership of r15 and r11"
            (work / "homes.s").write_bytes(listing)
            executable(work / "native", run([assembler, "homes.s", target], work).stdout)
            run([*asm_driver, "homes.s", "-o", "system.o"], work)
            run([linker, "-static", "-e", "_start", "-o", "system", "system.o"], work)
            for image in ("native", "system"):
                result = run([str(work / image)], work, expected=42)
                assert not result.stdout and not result.stderr
    print("Linux x86 register homes: calls, spills, wide calls, narrow stores and guard fallback")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("compiler", type=lambda f: str(pathlib.Path(f).resolve()))
    p.add_argument("assembler", type=lambda f: str(pathlib.Path(f).resolve()))
    p.add_argument("--clang", default="clang")
    p.add_argument("--gnu-as", help="use GNU as instead of Clang")
    p.add_argument("--ld", default="ld")
    p.add_argument("--readelf", default="readelf")
    p.add_argument("--objcopy", default="objcopy")
    p.add_argument("--self-build", action="store_true")
    a = p.parse_args()
    asm_driver = ([a.gnu_as, "--64"] if a.gnu_as else
                  [a.clang, "--target=x86_64-unknown-linux-gnu",
                   "-c", "-x", "assembler"])
    fixtures = pathlib.Path(__file__).resolve().parent / "fixtures" / "elf-asm"
    verify(a.compiler, a.assembler, asm_driver, a.ld, a.readelf, fixtures)
    verify_imul(a.assembler, asm_driver, a.objcopy, fixtures)
    verify_compiler_imul(a.compiler, a.assembler, asm_driver, a.ld, fixtures)
    verify_register_homes(a.compiler, a.assembler, asm_driver, a.ld, fixtures)

    if a.self_build:
        repo = pathlib.Path(__file__).resolve().parent.parent
        src = "compiler/main.zcr"
        modules = run([sys.executable, "-I", "-B", "tools/tool_policy.py",
                       "--live-main-module-args"], repo).stdout.decode("ascii").splitlines()
        flags = ["--target=linux-x86_64", "--stack=compiler", *modules]
        with tempfile.TemporaryDirectory(prefix="zincar-elf-self-") as tmp:
            work = pathlib.Path(tmp)
            (work / "shared.s").write_bytes(run(
                [a.compiler, src, *flags, "--emit=elf-asm"], repo).stdout)
            (work / "legacy.cas").write_bytes(run([a.compiler, src, *flags], repo).stdout)
            base = run([a.assembler, "legacy.cas", flags[0]], work).stdout
            native = run([a.assembler, "shared.s", flags[0]], work).stdout
            assert native == base, "standard syntax changed the native compiler image"
            executable(work / "native-compiler", native)
            (work / "compute.zcr").write_bytes(
                (repo / "tests/fixtures/elf-asm/compute.zcr").read_bytes())
            run([a.clang, "--target=x86_64-unknown-linux-gnu", "-c",
                 "shared.s", "-o", "shared.o"], work)
            run([a.ld, "-static", "-e", "_start", "-o", "external-compiler",
                 "shared.o"], work)
            native_out = run([str(work / "native-compiler"), "compute.zcr", flags[0]], work)
            ext_out = run([str(work / "external-compiler"), "compute.zcr", flags[0]], work)
            assert native_out.stdout and native_out.stdout == ext_out.stdout
            assert not native_out.stderr and not ext_out.stderr
            print("Linux ELF shared assembly: both self-built compilers emitted identical CAS")
