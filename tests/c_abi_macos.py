"""Darwin C ABI: execute on macOS or cross-assemble without claiming execution."""
import argparse
import os
import platform
import struct
import tempfile
from pathlib import Path

from c_abi_linux import (DRIVER, EXPECTED_EXPORTS, MODULES, SRC, check_ordinary_and_errors,
                         emit_named, run)


def macho_external_symbols(path, cpu):
    data = path.read_bytes()
    magic, actual_cpu, _, kind, commands = struct.unpack_from("<5I", data)
    assert (magic, actual_cpu, kind) == (0xFEEDFACF, cpu, 1), path
    pos = 32
    result = {}
    for _ in range(commands):
        cmd, length = struct.unpack_from("<II", data, pos)
        if cmd == 2:  # LC_SYMTAB
            table, count, strings, _ = struct.unpack_from("<IIII", data, pos + 8)
            for i in range(count):
                offset, typ, section = struct.unpack_from("<IBB", data, table + i * 16)
                if typ & 1:  # N_EXT
                    at = strings + offset
                    result[data[at:data.index(b"\0", at)].decode()] = section != 0
        pos += length
    return result


def check(work, clang, emit_only, arch):
    target = ["-target", arch + "-apple-macos14"]
    target_flag = "--target=macos-" + ("aarch64" if arch == "arm64" else "x86_64")
    cpu = 0x0100000C if arch == "arm64" else 0x01000007
    flags = [target_flag, "--safe"]
    for backend in ("native", "llvm"):
        for opt in (False, True):
            emit = [DRIVER, "emit-c-abi", *flags, "--backend=" + backend]
            if opt:
                emit.append("--opt")
            for stem, public, external in (
                ("pointers", "_z_forward", "_c_choose"),
                ("fncast", "_z_fncast_call", "_c_fn_symbol"),
                ("cstructs", "_z_size_complex", "_c_fill_complex"),
                ("aggregates", "_z_make_rect", "_c_make_rect"),
                ("extended", "_z_enum", "_c_enum_take"),
                ("float_bridge", "_z_split", "_c_split"),
                ("darwin_packed", "_z_packed", "_c_packed"),
                ("ffi_smoke", "_z_handle_identity", "_c_open"),
                ("ffi_out", "_z_out_i32", "_c_out_i32"),
            ):
                if stem == "darwin_packed" and arch != "arm64":
                    continue  # Packed stack slots are specific to AAPCS64 Darwin.
                asm = work / (stem + (".s" if backend == "native" else ".ll"))
                obj = work / (stem + ".o")
                text = run(work, [*emit, SRC / (stem + ".zcr")])
                assert b"_start:" not in text and b".note.GNU-stack" not in text
                if stem == "darwin_packed" and backend == "llvm":
                    for fragment in (b'define signext i8 @"z_tiny"(i8 signext', b'call signext i8',
                                     b' i16 zeroext'):
                        assert fragment in text, text
                asm.write_bytes(text)
                level = "-O2" if opt else "-O0"
                run(work, [clang, *target, level, "-c", asm, "-o", obj])
                exports = macho_external_symbols(obj, cpu)
                assert exports.get(public) is True and exports.get(external) is False, exports
                assert "_main" not in exports and "_start" not in exports, exports
                if emit_only:
                    if stem != "float_bridge":
                        run(work, [clang, *target, level, "-ffreestanding", "-c",
                                   SRC / (stem + ".c"), "-o", stem + "-host.o"])
                    continue
                for clevel in ("-O0", "-O2"):
                    exe = work / stem
                    run(work, [clang, *target, "-std=c11", "-Wall", "-Wextra", "-Werror",
                               clevel, SRC / (stem + ".c"), obj, "-o", exe])
                    run(work, [exe])
            print(f"Darwin {arch} C ABI {backend} {level}: " +
                  ("Mach-O cross-object PASS" if emit_only else "native C interop PASS"))
    for backend in ("native", "llvm"):
        for opt in (False, True):
            level = "-O2" if opt else "-O0"
            for entry, expected, missing, host in (
                ("named.zcr", EXPECTED_EXPORTS, (),
                 MODULES / "modules.c"),
                ("ffi_entry.zcr",
                 ("module_callback", "modules_direct", "modules_forward",
                  "modules_invoke", "modules_value"),
                 ("c_mod_add", "c_mod_invoke", "c_mod_register"),
                 MODULES / "ffi_modules.c"),
            ):
                emitted = emit_named(work, [DRIVER, "emit-c-abi"], MODULES / entry,
                                     backend, opt, target_flag)
                src = work / (entry[:-4] + ".s" if backend == "native"
                              else entry[:-4] + ".ll")
                obj = work / (entry[:-4] + ".o")
                src.write_bytes(emitted)
                run(work, [clang, *target, level, "-c", src, "-o", obj])
                exports = macho_external_symbols(obj, cpu)
                expected_symbols = {("_" + name): True for name in expected}
                expected_symbols.update({("_" + name): False for name in missing})
                assert exports == expected_symbols, exports
                if not emit_only:
                    exe = work / (entry[:-4] + "-" + backend +
                                  ("-opt" if opt else "-plain"))
                    run(work, [clang, *target, "-std=c11", "-Wall", "-Wextra", "-Werror",
                               "-O2", host, obj, "-o", exe])
                    run(work, [exe])
                print(f"Darwin {arch} named module C ABI {entry} {backend} {level}: " +
                      ("Mach-O cross-object PASS" if emit_only else "link+call PASS"))
    # The C probes carry static assertions for the same four-target layout table.
    run(work, [clang, "-target", "x86_64-apple-macos14", "-std=c11",
               "-Wall", "-Wextra", "-Werror", "-ffreestanding", "-O2", "-c",
               SRC / "cstructs.c", "-o", work / "cstructs-macx.o"])
    if not emit_only:
        check_ordinary_and_errors(work, [DRIVER, "build"], [DRIVER, "emit-c-abi"], MODULES,
                                  target_flag=target_flag)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--emit-only", action="store_true")
    parser.add_argument("--arch", choices=("arm64", "x86_64"))
    args = parser.parse_args()
    arch = args.arch or (platform.machine() if platform.system() == "Darwin" else "arm64")
    if not args.emit_only and (platform.system(), platform.machine()) != ("Darwin", arch):
        parser.error("native execution needs the matching macOS architecture; use --emit-only for cross-object checks")
    with tempfile.TemporaryDirectory(prefix="zincar-c-abi-darwin-") as d:
        check(Path(d), os.environ.get("CLANG", "clang"), args.emit_only, arch)
