"""Compare the installed Zincar inspector with the independent PE reference."""
import os
from pathlib import Path
import runpy
import struct
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
TOOL = Path("tools/pecheck.zcr")


def exercise(root, cli, *, env=None):
    def command(args, *, timeout=30):
        return subprocess.run([*cli, *args], cwd=root, env=env,
                              capture_output=True, timeout=timeout)

    def inspect(*args):
        return command(["run", TOOL, "--", *args])

    with TemporaryDirectory(prefix="pecheck-script-", dir=root) as raw:
        work = Path(raw)
        image = (work / "hello.exe").relative_to(root)
        # The installed Windows batch driver already targets Windows and
        # accepts --target only for emit-c-abi. POSIX must cross-build.
        target = [] if os.name == "nt" else ["--target=windows-x86_64"]
        built = command(["build", "examples/hello.zcr", *target, "--raw", "-o", image],
                        timeout=90)
        assert built.returncode == 0, built
        original = (root / image).read_bytes()
        # Preserved overlay tests both reading across multiple buffer growths
        # and using actual file length, not SizeOfImage, in the normal report.
        (root / image).write_bytes(original + b"x" * 49153)
        oracle = runpy.run_path(str(ROOT / "tests/pecheck_reference.py"))
        shape = oracle["PE"]((root / image).read_bytes())
        imports = shape.check()
        assert shape._reloc_count > 0 and len(imports) >= 3
        sections = " ".join("%s(0x%x)" % (s["name"], s["vsize"]) for s in shape.sections)
        expected = ("PE-OK: PE32+ x86-64 console, %d bytes, sections %s, imports %s\n"
                    "entry=0x%x image=0x%x image_size=0x%x relocs=%d\n") % (
            len(shape.b), sections, ",".join(sorted(imports)), shape.entry,
            shape.image_base, shape.size_image, shape._reloc_count)
        result = inspect(image)
        assert (result.returncode, result.stdout, result.stderr) == (0, expected.encode(), b""), result

        corrupt = (work / "invalid.exe").relative_to(root)
        cases = [b"", original[:63], original[:shape.opt + 239]]
        imp, size = shape.dirs[1]
        imp_offset = shape.rva_off(imp, size)
        iat_offset = shape.rva_off(struct.unpack_from("<I", original, imp_offset + 16)[0], 8)
        rel, size = shape.dirs[5]
        reloc_offset = shape.rva_off(rel, size)
        for at, data in (
            (shape.pe + 4, b"\0\0"),                     # architecture
            (shape.opt + 16, b"\0" * 4),                  # entry
            (shape.opt + 32, b"\0" * 4),                  # section alignment
            (shape.opt + 70, b"\0\0"),                    # no NX compatibility
            (shape.opt + 120, b"\0" * 4),                 # no import directory
            (iat_offset, b"\xff" * 8),                    # unequal IAT/ILT
            (reloc_offset + 4, struct.pack("<I", 6)),      # undersized block
            (reloc_offset + 8, struct.pack("<H", 0x1000)), # unsupported type
        ):
            cases.append(original[:at] + data + original[at + len(data):])
        for payload in cases:
            try:
                oracle["PE"](payload).check()
            except (oracle["PEError"], struct.error):
                pass
            else:
                raise AssertionError("corrupt fixture passed the reference")
            (root / corrupt).write_bytes(payload)
            result = inspect(corrupt)
            assert (result.returncode, result.stdout) == (1, b""), result
            assert result.stderr.startswith(b"PE-INVALID: "), result
        missing = inspect((work / "missing.exe").relative_to(root))
        assert (missing.returncode, missing.stdout) == (1, b""), missing
        assert missing.stderr.startswith(b"PE-INVALID: "), missing

    for args in ((), ("file.exe", "--run")):
        result = inspect(*args)
        assert (result.returncode, result.stdout) == (2, b""), result
        assert result.stderr.startswith(b"usage: "), result


if __name__ == "__main__":
    cli = ([Path(os.environ["SystemRoot"]) / "System32/cmd.exe", "/d", "/v:off", "/c",
            r"bin\zincar.cmd"] if os.name == "nt" else [ROOT / "bin/zincar"])
    exercise(ROOT, cli)
    print("PE CHECK PASS: exact reference report, corrupted images, I/O and usage")
