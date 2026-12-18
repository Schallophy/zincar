"""Check the shared Zincar SHA-256 against hashlib, including padding edges."""
import hashlib
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SIZES = (0, 1, 3, 55, 56, 57, 63, 64, 65, 119, 120, 127, 128, 129, 4096)


def main():
    with tempfile.TemporaryDirectory(prefix="zincar-sha256-") as directory:
        src = Path(directory) / "vectors.zcr"
        exe = Path(directory) / "vectors"
        src.write_text(
            f'include "{ROOT / "rt/zcr.zcr"}";\n'
            f'include "{ROOT / "lib/sha256.zcr"}";\n'
            "fn main() i64 {\n"
            "    let p = alloc(4096);\n"
            "    let out = alloc(32);\n"
            '    sha256("abc", 3, out); zcr_write_n(1, out, 32);\n'
            "    var i = 0;\n"
            "    while (i < 4096) { put8(p + i, (i * 109 + 97) & 255); i = i + 1; }\n"
            + "".join(f"    sha256(p, {n}, out); zcr_write_n(1, out, 32);\n" for n in SIZES)
            + "    return 0;\n}\n", encoding="utf-8"
        )
        data = bytes((i * 109 + 97) & 255 for i in range(4096))
        # This exercises the low-level SHA implementation used by bootstrap.
        for flags in ([], ["--opt"]):
            subprocess.run([str(ROOT / "bin/zincar"), "build", str(src), "--raw", *flags, "-o", str(exe)],
                           cwd=ROOT, check=True)
            output = subprocess.check_output([str(exe)])
            assert output[:32].hex() == (
                "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
            )
            output = output[32:]
            assert len(output) == 32 * len(SIZES)
            for i, n in enumerate(SIZES):
                assert output[32 * i:32 * (i + 1)] == hashlib.sha256(data[:n]).digest(), (n, flags)
    print("PASS: shared SHA-256 padding and multiblock vectors, raw and raw --opt")


if __name__ == "__main__":
    main()
