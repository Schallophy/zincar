"""Intel Mach-O parity gate; native Intel is required by default."""
import argparse
import ctypes
import errno
import pathlib
import platform
import re
import struct
import sys
import subprocess
import tempfile

FIXTURES = pathlib.Path(__file__).resolve().parent / "fixtures"
ROOT = FIXTURES.parent.parent
SEED_OUTPUT = b"seed ABI\n"
TARGET = "--target=macos-x86_64"


def invoke(args, cwd, status=0, env=None):
    p = subprocess.run(args, cwd=cwd, capture_output=True, timeout=60, env=env)
    if p.returncode != status:
        raise AssertionError((args, p.returncode, status, p.stdout, p.stderr))
    return p


def native_intel():
    if (platform.system(), platform.machine()) != ("Darwin", "x86_64"):
        return False
    # Query this process, not a possibly differently translated child.
    value = ctypes.c_int()
    size = ctypes.c_size_t(ctypes.sizeof(value))
    lib = ctypes.CDLL(None, use_errno=True)
    probe = lib.sysctlbyname(b"sysctl.proc_translated", ctypes.byref(value),
                            ctypes.byref(size), None, 0)
    if probe == 0:
        return size.value == ctypes.sizeof(value) and value.value == 0
    return ctypes.get_errno() == errno.ENOENT


def emit_fixtures(args, work):
    for name in ("argv.zcr", "startup.zcr", "generated-split.zcr",
                 "external.s", "companion.s"):
        (work / name).write_bytes((FIXTURES / "macho-intel" / name).read_bytes())
    (work / "compute.zcr").write_bytes(
        (FIXTURES / "elf-asm" / "compute.zcr").read_bytes())
    for extra in ([TARGET, "--stack-guard"], ["--target=linux-x86_64"]):
        check = invoke([args.compiler, "argv.zcr", args.emit_flag, *extra], work, 2)
        assert not check.stdout and b"requires Intel macOS native assembly" in check.stderr
    for output, source, opt in (("compute", "compute", ["--no-opt"]), ("argv", "argv", ["--no-opt"]),
                                ("argv-opt", "argv", ["--opt"]), ("startup", "startup", ["--no-opt"]),
                                ("generated-split", "generated-split", ["--opt", "--no-inline"])):
        result = invoke(
            [args.compiler, source + ".zcr", TARGET, args.emit_flag, *opt], work)
        assert result.stdout and not result.stderr
        (work / (output + ".s")).write_bytes(result.stdout)
    # Only transport directives are added by the gate. Neither the call nor
    # the definition is handwritten; both come from the same compiler run.
    generated = (work / "generated-split.s").read_bytes()
    pivot = b"\nmacho_split_step:\n"
    assert generated.count(pivot) == 1
    caller, callee = generated.split(pivot)
    assert re.search(rb"(?m)^[ \t]+call macho_split_step$", caller)
    assert b"\nmain:\n" in caller
    (work / "generated-split.s").write_bytes(caller + b"\n")
    (work / "generated-companion.s").write_bytes(
        b".intel_syntax noprefix\n.text\n.globl macho_split_step\n" + pivot + callee)


def native_image(args, work, source, companion=None, symbol=None):
    native = [args.assembler, source + ".s", TARGET]
    if companion:
        unresolved = invoke(native, work, status=1)
        assert not unresolved.stdout and symbol.encode() in unresolved.stderr
        native.append("--source=" + companion)
    payload = invoke(native, work).stdout
    assert_static_image(payload)
    return payload


def assert_static_image(payload):
    # Check the actual x86_64 executable header, legacy entry and signature command.
    magic, cpu, _, kind, count, command_bytes = struct.unpack_from("<6I", payload)
    assert (magic, cpu, kind) == (0xFEEDFACF, 0x01000007, 2)
    assert 32 + command_bytes <= len(payload)
    pos, commands = 32, []
    for _ in range(count):
        cmd, size = struct.unpack_from("<2I", payload, pos)
        assert size >= 8 and pos + size <= 32 + command_bytes
        commands.append(cmd)
        pos += size
    assert pos == 32 + command_bytes
    assert 5 in commands and 0x1D in commands and 0x80000028 not in commands


def macho_object(path):
    """Read the text relocations and symbol table from a Clang x86_64 object."""
    data = path.read_bytes()
    magic, cpu, _, kind, count = struct.unpack_from("<5I", data)
    assert (magic, cpu, kind) == (0xFEEDFACF, 0x01000007, 1)
    text_relocs, symbols = [], []
    offset = 32
    for _ in range(count):
        command, size = struct.unpack_from("<2I", data, offset)
        if command == 0x19:  # LC_SEGMENT_64
            for index in range(struct.unpack_from("<I", data, offset + 64)[0]):
                section = offset + 72 + index * 80
                if data[section:section + 16].rstrip(b"\0") == b"__text":
                    start, nreloc = struct.unpack_from("<2I", data, section + 56)
                    text_relocs.extend(struct.unpack_from("<II", data, start + k * 8)[1]
                                       for k in range(nreloc))
        if command == 2:  # LC_SYMTAB
            symoff, nsyms, stroff = struct.unpack_from("<3I", data, offset + 8)
            for k in range(nsyms):
                strx, typ = struct.unpack_from("<IB", data, symoff + k * 16)
                start = stroff + strx
                symbols.append((data[start:data.index(b"\0", start)], typ))
        offset += size
    return text_relocs, symbols


def cross_clang_check(args, work):
    for name in ("generated-split", "generated-companion"):
        invoke([args.cross_clang, "--target=x86_64-apple-macos10.15",
                "-c", name + ".s", "-o", name + ".o"], work)
    relocs, imports = macho_object(work / "generated-split.o")
    _, exports = macho_object(work / "generated-companion.o")
    symbol = b"macho_split_step"
    # x86_64 branch relocation: external, rel32, PC-relative; inspect the
    # referenced symbol, not just some unrelated relocation in this object.
    assert any(record >> 24 == 0x2D and
               imports[record & 0xFFFFFF] == (symbol, 1)
               for record in relocs), (relocs, imports)
    assert (symbol, 0xF) in exports, exports  # N_SECT | N_EXT
    print("cross Clang: real X86_64_RELOC_BRANCH to generated companion", flush=True)


def startup_cases(app, work, stdout=b""):
    # Includes argv[0]. Probe the exact old edges and substantially larger
    # vectors, with a clean environment in all cases.
    for argc, envc in ((1, 0), (63, 127), (64, 128), (65, 129), (513, 400)):
        cli = [] if argc == 1 else [f"{argc}:{envc}", *(["A"] * (argc - 3)), "Z"]
        env = {} if not envc else {**{f"ZINC_{i}": "A" for i in range(envc - 1)}, "Z": "Y"}
        result = invoke([str(app), *cli], work, status=42, env=env)
        assert (result.stdout, result.stderr) == (stdout, b""), result


def seed_parity(args, work):
    source = "seed-abi.zcr"
    (work / source).write_bytes((FIXTURES / "macho-intel" / source).read_bytes())
    # The Python driver uses its own assembler (asm0) and legacy CAS
    # contract. The live backend independently emits standard Intel .s.
    seed = [sys.executable, "-I", "-B", str(ROOT / "zincarc"), source]
    expected = invoke([*seed, TARGET, "-o", "-"], work)
    assert not expected.stderr
    assert_static_image(expected.stdout)
    live_outputs = []
    for name, flags in (("seed-abi-live", ["--no-opt"]),
                        ("seed-abi-live-opt", ["--opt", "--no-inline"])):
        result = invoke([args.compiler, source, TARGET, args.emit_flag, *flags], work)
        assert result.stdout and not result.stderr
        (work / (name + ".s")).write_bytes(result.stdout)
        if flags:
            assert re.search(rb"(?m)^[ \t]+call stack_args$", result.stdout)
        live_outputs.append((work / name, native_image(args, work, name)))
    if args.cross_assembly_only:
        print(f"{args.coverage}: Python seed and live emitted valid Intel Mach-O")
        return

    seed_app = work / "seed-abi-python"
    # On real Intel the no-target path must autodetect x86_64. An ARM64
    # Python local Rosetta smoke explicitly selects Intel instead.
    implicit = [] if platform.machine() == "x86_64" else [TARGET]
    result = invoke([*seed, *implicit, "-o", str(seed_app)], work)
    assert not result.stdout and not result.stderr
    assert seed_app.read_bytes() == expected.stdout
    for path, payload in live_outputs:
        path.write_bytes(payload)
        path.chmod(0o755)
    for image in [seed_app, *(path for path, _ in live_outputs)]:
        invoke(["codesign", "--verify", str(image)], work)
        startup_cases(image, work, SEED_OUTPUT)
    print(f"{args.coverage}: Python seed and live assembly startup/syscall/argument ABI parity", flush=True)


def verify(args, work):
    emit_fixtures(args, work)
    if args.cross_clang:
        cross_clang_check(args, work)
    for source, cli, status, stdout in (
        ("compute", [], 42, b""),
        ("argv", ["A"], 42, b"arg\n"),
        ("argv-opt", ["A"], 42, b"arg\n"),
        ("startup", [], 42, b""),
        ("external", [], 37, b"x86\n"),
        ("generated-split", [], 42, b""),
    ):
        symbol, companion = None, None
        if source == "external":
            symbol, companion = "_macho_intel_step", "companion.s"
        elif source == "generated-split":
            symbol, companion = "macho_split_step", "generated-companion.s"
        payload = native_image(args, work, source, companion, symbol)
        if args.cross_assembly_only:
            print(f"{args.coverage}: {source}: bundled output/relocation passed", flush=True)
            continue
        inputs = [source + ".s"] + ([companion] if companion else [])
        app = work / (source + "-bundled")
        apple = work / (source + "-apple")
        app.write_bytes(payload)
        app.chmod(0o755)
        assert b"LC_UNIXTHREAD" in invoke(["xcrun", "otool", "-l", str(app)], work).stdout

        objects = []
        for file in inputs:
            obj = file + ".o"
            invoke(["xcrun", "clang", "-arch", "x86_64", "-c", file, "-o", obj], work)
            objects.append(obj)
        if source.startswith("argv"):
            relocs = invoke(["xcrun", "otool", "-rv", objects[0]], work).stdout
            assert re.search(rb"\bSIGNED\b[^\n]*\.str[0-9]+", relocs), relocs
        if symbol:
            expected = symbol.encode()
            assert expected in invoke(["xcrun", "nm", "-u", objects[0]], work).stdout
            relocs = invoke(["xcrun", "otool", "-rv", objects[0]], work).stdout
            assert re.search(rb"\bBRANCH\b[^\n]*" + expected, relocs), relocs
            exports = invoke(["xcrun", "nm", "-gU", objects[1]], work).stdout
            assert re.search(rb"(?m)[ \t]T[ \t]+" + expected + rb"$", exports), exports
        entry = "_start" if source == "external" else "_zincar_dyld_start"
        invoke(["xcrun", "clang", "-arch", "x86_64", "-nostartfiles", "-Wl,-e," + entry,
                *objects, "-o", str(apple)], work)
        assert b"PIE" in invoke(["xcrun", "otool", "-hv", str(apple)], work).stdout
        assert b"LC_MAIN" in invoke(["xcrun", "otool", "-l", str(apple)], work).stdout
        invoke(["codesign", "--sign", "-", "--force", str(apple)], work)
        for image in (app, apple):
            invoke(["codesign", "--verify", str(image)], work)
            if source == "startup":
                startup_cases(image, work)
                continue
            result = invoke([str(image), *cli], work, status)
            assert result.stdout == stdout and not result.stderr
            if source.startswith("argv"):
                bad = invoke([str(image), "B"], work, status=10)
                assert not bad.stdout and not bad.stderr
        print(f"{args.coverage}: {source}: shared assembly passed (exit {status})", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("compiler", type=lambda a: str(pathlib.Path(a).resolve()))
    p.add_argument("assembler", type=lambda a: str(pathlib.Path(a).resolve()))
    p.add_argument("--emit-flag", default="--emit=macho-intel-asm",
                   help="candidate Intel Mach-O assembly flag (use --emit-flag=--...)")
    p.add_argument("--rosetta-smoke", action="store_true",
                   help="allow Apple Silicon smoke only; not native Intel acceptance")
    p.add_argument("--cross-assembly-only", action="store_true",
                   help="check x86_64 cross-generated source and bundled assembly without execution")
    p.add_argument("--seed-parity", action="store_true",
                   help="also test the independent frozen Python compiler/assembler path")
    p.add_argument("--cross-clang", metavar="CLANG",
                   help="also use Clang to verify the separate Mach-O object relocation")
    a = p.parse_args()
    if a.cross_assembly_only:
        a.coverage = "Cross-assembly only (no Apple linking or execution)"
    elif native_intel():
        a.coverage = "Native Intel Mac"
    elif a.rosetta_smoke and platform.system() == "Darwin":
        a.coverage = "Rosetta smoke (not native Intel acceptance)"
    else:
        p.exit(2, "requires native x86-64 macOS; no default migration may rely on this run\n")
    with tempfile.TemporaryDirectory(prefix="zincar-intel-macho-") as tmp:
        work = pathlib.Path(tmp)
        verify(a, work)
        if a.seed_parity:
            seed_parity(a, work)
