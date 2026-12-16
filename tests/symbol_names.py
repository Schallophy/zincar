"""Exercise more than 2048 generated data names in a single module."""
from pathlib import Path
import re
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"


def run(*args, status=0):
    p = subprocess.run(args, cwd=ROOT, capture_output=True, timeout=90)
    assert p.returncode == status, p.stderr
    return p.stdout


def source():
    groups = 44
    lines = ['import "std:args";']
    for group in range(groups):
        lines.append(f"fn select{group}(x: i64) str {{")
        for case in range(50):
            lines.append(f'if (x == {case}) {{ return "lit-{group:02}-{case:02}"; }}')
        lines.append('return ""; }')
    lines.append("fn main() i64 {")
    lines.append("let x = args::count(); var total = 0;")
    for group in range(groups):
        lines.append(f"total = total + len(select{group}(x));")
    lines.append("if (total == 396) { return 42; } return 1; }")
    return "\n".join(lines) + "\n"


with tempfile.TemporaryDirectory(prefix="zincar-symbols-") as directory:
    work = Path(directory)
    src = work / "symbols.zcr"
    exe = work / "symbols"
    src.write_text(source(), encoding="ascii")
    output = run(CLI, "emit-elf-asm", src, "--safe")
    assert len(set(re.findall(rb"(?m)^\.str[0-9]+:", output))) >= 2200
    for flags in ((), ("--opt",)):
        run(CLI, "build", src, "--safe", *flags, "-o", exe)
        run(exe, status=42)
print("2200 distinct literals: emitted symbols and native checked binaries PASS")
