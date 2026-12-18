"""Run the staged compiler-private storage and existing Text transfer on Linux."""
import argparse
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
IR_EVENTS = ROOT / "ir" / "test_memory_events.py"


def run(command, want=0, data=None):
    p = subprocess.run(command, cwd=ROOT, input=data, capture_output=True, timeout=30)
    assert p.returncode == want, (command, p.returncode, p.stderr.decode(errors="replace"))
    return p.stdout


def check_ir(source, want, expected):
    events = json.loads(run([sys.executable, "-I", "-B", IR_EVENTS,
                             "--want", str(want), "--oom-size", str((1 << 60) + 16)],
                            data=source))
    assert [tuple(event) for event in events] == expected, events


def staged_events():
    huge = (1 << 60) + 16
    events = []
    for cap in (4095, 4096, 4097, 16384):
        prep = cap + 16
        events.extend([("alloc", cap), ("oom", huge),
                       ("alloc", prep), ("free", cap), ("oom", huge),
                       ("alloc", prep), ("free", prep), ("free", prep)])
    return events


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, default=ROOT / ".build/zincar1")
    parser.add_argument("--assembler", type=Path, default=ROOT / ".build/zincar-as")
    args = parser.parse_args()
    compiler = args.compiler.resolve()
    assembler = args.assembler.resolve()
    cases = [
        ("text-storage", 0, staged_events()),
        # One mapping per initial fixture buffer; the actual public swap,
        # invalid UTF-8, and configured-limit failures all allocate nothing.
        ("text-swap", 42, [("alloc", 1), ("alloc", 3), ("free", 1), ("free", 3)]),
    ]
    with tempfile.TemporaryDirectory(prefix="zincar-staged-text-") as tmp:
        tmp = Path(tmp)
        for name, want, expected in cases:
            fixture = ROOT / "tests" / "fixtures" / (name + ".zcr")
            for opt in ([], ["--opt"]):
                flags = ["--safe", "--stdlib-root=" + str(ROOT / "lib"), *opt]
                asm = tmp / (name + ".cas")
                asm.write_bytes(run([compiler, fixture, "--emit=asm", *flags]))
                exe = tmp / name
                exe.write_bytes(run([assembler, asm]))
                exe.chmod(0o700)
                run([exe], want)
                ir = run([compiler, fixture, "--emit=ir", *flags])
                check_ir(ir, want, expected)
    print("PASS: staged Text storage and public raw swap, native and IR (plain/opt)")


if __name__ == "__main__":
    main()
