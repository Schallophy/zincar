"""Exercise narrow local Text copies through the public CLI and IR trace CLI."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin" / "zincar"
TRACE = ROOT / "ir" / "test_memory_events.py"
FIX = ROOT / "tests" / "fixtures"
COMPILER = ROOT / ".build" / "zincar1"


def run(cmd, want=0, data=None):
    p = subprocess.run(cmd, cwd=ROOT, input=data, capture_output=True, timeout=180)
    assert p.returncode == want, (cmd, p.returncode, p.stdout, p.stderr)
    return p.stdout, p.stderr


def trace(path, flags, *, want=0, oom_args=()):
    ir, _ = run([COMPILER, path, "--emit=ir", "--stdlib-root=" + str(ROOT / "lib"), *flags])
    events, _ = run([sys.executable, "-I", "-B", TRACE, "--want", str(want), *oom_args], data=ir)
    return json.loads(events)


def main():
    with tempfile.TemporaryDirectory(prefix="zincar-local-text-") as tmp:
        tmp = Path(tmp)
        for opt in ([], ["--opt"]):
            flags = ["--safe", *opt]
            local = FIX / "text-prepared-local.zcr"
            raw = FIX / "text-swap.zcr"
            for source, want in ((local, 0), (raw, 42)):
                exe = tmp / source.stem
                run([CLI, "build", source, *flags, "-o", exe])
                run([exe], want)
            assert trace(local, flags) == [
                ["alloc", 19], ["alloc", 22], ["free", 19], ["alloc", 22],
                ["free", 22], ["free", 22], ["alloc", 17], ["free", 17],
                ["alloc", 4096], ["alloc", 4112], ["free", 4112], ["free", 4096],
                ["alloc", 17], ["free", 17],
            ]
            assert trace(local, flags, want=7, oom_args=("--oom-size", "22", "--oom-match", "2")) == [
                ["alloc", 19], ["alloc", 22], ["free", 19], ["oom", 22], ["free", 22],
            ]
            assert trace(raw, flags, want=42) == [
                ["alloc", 1], ["alloc", 3], ["free", 1], ["free", 3],
            ]
        for index, (source, diag) in enumerate([
            ("fn f(t: Text) i64 { let copy = t; return text_len(copy); }"
             " fn main() i64 { let a = text(); return f(a); }",
             "Text may only be named directly"),
            ("fn make() Text { let a = text(); return a; }"
             " fn main() i64 { let a = make(); let copy = a; return text_len(copy); }",
             "copy requires a locally prepared Text origin"),
            ("fn f() Text { let a = text(); let copy = a; return copy; }"
             " fn main() i64 { let a = f(); return text_len(a); }",
             "cannot return a locally prepared Text"),
            ("fn main() i64 { let a = text(); let b = a; let raw = owned_bytes();"
             " return text_swap_bytes(b, raw); }",
             "cannot swap locally prepared Text with raw bytes"),
            ("fn main() i64 { let a = text(); if (1) { let b = a; return text_len(b); } return 0; }",
             "require a direct safe function body statement"),
            ('import "std:result";\n'
             "fn f() result::Result<Text,i64> { let a = text(); let b = a;"
             " return result::Result<Text,i64>.Ok(b); }"
             " fn main() i64 { match (f()) { case Ok(t) { return text_len(t); }"
             " case Err(e) { return e; } } return 0; }",
             "cannot return a locally prepared Text"),
        ]):
            path = tmp / f"reject-{index}.zcr"
            path.write_text(source + "\n")
            _, stderr = run([CLI, "build", path, "--safe", "-o", tmp / f"reject-{index}"], 1)
            assert diag in stderr.decode(), stderr
    print("PASS: local prepared Text and legacy raw swap, CLI/native/IR, default/opt")


if __name__ == "__main__":
    main()
