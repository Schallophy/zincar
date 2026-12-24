"""Exercise narrow local Text copies through the public CLI and IR trace CLI."""
import json
import platform
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin" / "zincar"
TRACE = ROOT / "ir" / "test_memory_events.py"
LOCAL = Path("tests/fixtures/text-prepared-local.zcr")
RETURNED = Path("tests/fixtures/text-returned-snapshot.zcr")
RAW = Path("tests/fixtures/text-swap.zcr")


def exercise(compiler, root, target, work, *, build, env=None):
    def run(cmd, *, want=0, data=None, cwd=work):
        p = subprocess.run(cmd, cwd=cwd, env=env, input=data, capture_output=True, timeout=90)
        assert (p.returncode, p.stderr) == (want, b""), (cmd, p.returncode, p.stdout, p.stderr)
        return p.stdout

    def emit_ir(path, flags):
        return subprocess.run(
            [compiler, path.as_posix(), "--safe", "--emit=ir", "--target=" + target,
             "--stdlib-root=" + (root / "lib").as_posix(), *flags],
            cwd=root, env=env, capture_output=True, timeout=90)

    def traces(path, flags, *cases):
        ir = emit_ir(path, flags)
        assert ir.returncode == 0 and ir.stdout and not ir.stderr, ir
        case_args = [part for want, size, match in cases
                     for part in ("--case", str(want), str(size), str(match))]
        events = run([sys.executable, "-I", "-B", TRACE, *case_args],
                     data=ir.stdout)
        return json.loads(events)

    for suffix, flags in (("", ()), ("-opt", ("--opt",))):
        for source, want in ((LOCAL, 0), (RETURNED, 0), (RAW, 42)):
            exe = build(source.stem + suffix, source, *flags)
            assert not run([exe], want=want)
        normal, oom = traces(LOCAL, flags, (0, -1, 0), (7, 22, 2))
        assert normal == [
            ["alloc", 19], ["alloc", 22], ["free", 19], ["alloc", 22],
            ["free", 22], ["free", 22], ["alloc", 17], ["free", 17],
            ["alloc", 4096], ["alloc", 4112], ["free", 4112], ["free", 4096],
            ["alloc", 17], ["free", 17],
        ]
        assert oom == [
            ["alloc", 19], ["alloc", 22], ["free", 19], ["oom", 22], ["free", 22],
        ]
        normal, oom = traces(RETURNED, flags, (0, -1, 0), (7, 18, 0))
        assert normal == [
            ["alloc", 17], ["alloc", 18], ["free", 17], ["alloc", 1],
            ["alloc", 1], ["alloc", 1], ["alloc", 19], ["free", 19],
            ["alloc", 19], ["free", 19], ["alloc", 19], ["alloc", 19],
            ["free", 19], ["free", 19], ["free", 1], ["free", 1],
            ["free", 1], ["free", 18],
        ]
        assert oom == [
            ["alloc", 17], ["oom", 18], ["free", 17],
        ]
        assert traces(RAW, flags, (42, -1, 0)) == [[
            ["alloc", 1], ["alloc", 3], ["free", 1], ["free", 3],
        ]]
    for index, (source, diag) in enumerate([
        ("fn f(t: Text) i64 { let copy = t; return text_len(copy); }"
         " fn main() i64 { let a = text(); return f(a); }",
         "Text may only be named directly"),
        ("fn make() Text { let a = text(); return a; }"
         " fn main() i64 { let a = make(); let copy = a; return text_len(copy); }",
         "copy requires a locally prepared Text origin"),
        ("fn f(t: Text) Text { return t; }"
         " fn main() i64 { let x = text(); let y = f(x); return text_len(y); }",
         "cannot return a read-only Text parameter"),
        ("fn main() i64 { let a = text(); let b = a; let raw = owned_bytes();"
         " return text_swap_bytes(b, raw); }",
         "cannot swap locally prepared Text with raw bytes"),
        ("fn main() i64 { let a = text(); if (1) { let b = a; return text_len(b); } return 0; }",
         "require a direct safe function body statement"),
        ('use std.result\n'
         "fn f(t: Text) result::Result<Text,i64> {"
         " return result::Result<Text,i64>.Ok(t); }"
         " fn main() i64 { let x = text(); match (f(x)) { case Ok(t) { return text_len(t); }"
         " case Err(e) { return e; } } return 0; }",
         "cannot return a read-only Text parameter"),
    ]):
        path = work / f"text-prepared-reject-{index}.zcr"
        path.write_text(source + "\n", encoding="utf-8")
        ir = emit_ir(path, ())
        assert ir.returncode != 0 and diag.encode() in ir.stderr, ir
    print("PASS: local and returned prepared Text and legacy raw swap, native/IR, default/opt")


def main():
    target, compiler = {
        ("linux", "x86_64"): ("linux-x86_64", "zincar1"),
        ("darwin", "arm64"): ("macos-aarch64", "zincar1.aarch64"),
        ("darwin", "x86_64"): ("macos-x86_64", "zincar1.macos"),
    }[(sys.platform, platform.machine())]
    with tempfile.TemporaryDirectory(prefix="zincar-local-text-") as directory:
        work = Path(directory)

        def build(name, source, *flags):
            exe = work / name
            subprocess.run([CLI, "build", source, "--safe", *flags, "-o", exe],
                           cwd=ROOT, check=True, timeout=90)
            return exe

        exercise(ROOT / ".build" / compiler, ROOT, target, work, build=build)


if __name__ == "__main__":
    if sys.platform == "win32":
        raise SystemExit("Run tests/windows_install.py to test the newly installed compiler.")
    main()
