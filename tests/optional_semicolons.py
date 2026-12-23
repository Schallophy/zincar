"""Exercise the live compiler's optional statement terminators."""
import os
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DRIVER = [sys.executable, "-B", str(ROOT / "bin/zincar")]


def check(base):
    src = base / "demo.zcr"
    helper = base / "arith.zcr"
    helper.write_text(
        'module arith\npub fn add(a: i64, b: i64) i64 {\n'
        '    return a +\n        b\n}\n', encoding="utf-8"
    )
    src.write_bytes(
        b'use arith // use boundary\r\n'
        b'const seed = 38\r\n'
        b'fn noop() {\r\n    return\r\n}\r\n'
        b'fn main() i64 {\r\n'
        b'    var n = arith::add(\r\n        seed,\r\n        1\r\n    )\r\n'
        b'    n = n + 1 /* preserve the physical newline */\r\n'
        b'    noop()\r\n'
        b'    for (var i = 0; i < 2; i = i + 1) {\r\n'
        b'        n = n + 1\r\n    }\r\n'
        b'    return n\r\n}\r\n'
    )
    old = base / "legacy.zcr"
    old.write_text('fn main() i64 {\n    return\n        42;\n}\n', encoding="utf-8")
    exe = base / ("example.exe" if os.name == "nt" else "example")
    for source, flags in ((src, []), (src, ["--opt"]), (old, [])):
        subprocess.run([*DRIVER, "build", str(source), "--safe", *flags,
                        "--module-source", str(helper), "-o", str(exe)],
                       cwd=ROOT, check=True, timeout=120)
        p = subprocess.run([exe], cwd=base, capture_output=True, timeout=20)
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p
    for name, program in (
        ("same-line", "fn main() i64 {\n    let a = 1 let b = 41\n    return a + b\n}\n"),
        ("for-first", "fn main() i64 {\n    for (var i = 0\n        i < 1; i = i + 1) {}\n    return 42\n}\n"),
        ("for-second", "fn main() i64 {\n    for (var i = 0; i < 1\n        i = i + 1) {}\n    return 42\n}\n"),
    ):
        bad = base / (name + ".zcr")
        bad.write_text(program, encoding="utf-8")
        p = subprocess.run([*DRIVER, "check", str(bad)], cwd=ROOT, capture_output=True, timeout=120)
        assert p.returncode != 0 and b"Expected ';'" in p.stderr, p


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="zincar semicolons ") as directory:
        check(Path(directory))
    print("OPTIONAL LINE SEMICOLONS PASS")
