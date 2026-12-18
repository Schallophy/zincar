"""Run the staged compiler-private storage and existing Text transfer on Linux."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from ir.interp import Interp
from ir.model import parse


def run(command, want=0):
    p = subprocess.run(command, cwd=ROOT, capture_output=True, timeout=30)
    assert p.returncode == want, (command, p.returncode, p.stderr.decode(errors="replace"))
    return p.stdout


def check_ir(source, want, expected):
    model = Interp(parse(source.decode()))
    alloc, free = model.syscalls["mem_alloc"], model.syscalls["mem_free"]
    events, live = [], {}

    def track_alloc(size):
        if size == (1 << 60) + 16:
            events.append(("oom", size))
            return -12
        ptr = alloc(size)
        assert ptr > 0 and ptr not in live, (ptr, size)
        live[ptr] = size
        events.append(("alloc", size))
        return ptr

    def track_free(ptr, size):
        assert live.pop(ptr) == size, (ptr, size)
        code = free(ptr, size)
        assert code == 0, code
        events.append(("free", size))
        return code

    model.syscalls.update(mem_alloc=track_alloc, mem_free=track_free)
    result = model.call("main", [])
    assert result == want, (result, events)
    assert events == expected, events
    assert not live and not model.mappings, (live, model.mappings)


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
