"""Exercise opaque local owners, including deterministic syscall injection."""
from pathlib import Path
import platform
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]

CLI = ROOT / "bin/zincar"
POSITIVE = ROOT / "tests/fixtures/owned-bytes.zcr"
CLEANUP = ROOT / "tests/fixtures/owned-bytes-cleanup.zcr"


def run(argv, want=0):
    p = subprocess.run([str(x) for x in argv], cwd=ROOT, capture_output=True,
                       text=True, timeout=180)
    assert p.returncode == want, (argv, p.returncode, p.stdout, p.stderr)
    return p


def compile_ir(compiler, source):
    return run([compiler, source, "--emit=ir", "--safe",
                "--stdlib-root=" + str(ROOT / "lib")]).stdout


def check_rejections(work):
    cases = [
        ("let value = b;", "may only be named directly"),
        ("return b;", "may only be named directly"),
        ("let value = b[0];", "may only be named directly"),
        ("b = 0;", "may only be named directly"),
        ("bytes_reserve(b, bytes_len(b));", "mutably borrowed"),
        ("bytes_release(b); bytes_clear(b);", "after release"),
        ("bytes_release(b); bytes_release(b);", "after release"),
        ("if (1) { bytes_release(b); }", "direct safe function"),
        ("let x = bytes_release(b);", "must be a direct statement"),
        ("if (1) { let c = owned_bytes(); }", "direct safe function"),
        ("while (1) { bytes_release(b); }", "direct safe function"),
        ("while (1) { let c = owned_bytes(); }", "direct safe function"),
        ("if (1) { defer delay(1); }", "defer must be a direct statement"),
        ("let c = owned_bytes(-1);", "nonnegative integer literal"),
        ("let c = 1 + owned_bytes();", "let name = owned_bytes"),
        ("defer delay(b);", "may only be named directly"),
        ("delay(b);", "may only be named directly"),
    ]
    sources = [("fn delay(x:i64) i64 { return x; }\n"
                "fn main() i64 { let b = owned_bytes(); " + stmt
                + " return 0; }\n", want) for stmt, want in cases]
    sources.append(("fn make() f64 { let b = owned_bytes(); "
                    "return f64_from_i64(1); }\n"
                    "fn main() i64 { return i64_from_f64(make()); }\n",
                    "defer with f64 return is not supported"))
    for i, (source, want) in enumerate(sources):
        src = work / f"reject-{i}.zcr"
        src.write_text(source, encoding="utf-8")
        for flags in ([], ["--safe", "--opt"]):
            p = run([CLI, "check", src, *flags], want=1)
            assert want in p.stderr, (stmt, p.stderr)


# An isolated test host overrides the interpreter syscall table. This makes
# resource accounting and OOM deterministic without a production test knob.
EVENT_HOST = r'''
import importlib
import sys
sys.path.insert(0, sys.argv[1])
interp_module = importlib.import_module("ir.interp")
model_module = importlib.import_module("ir.model")

def check_events(ir):
    interp = interp_module.Interp(model_module.parse(ir))
    alloc = interp.syscalls["mem_alloc"]
    free = interp.syscalls["mem_free"]
    events = []

    def tracked_alloc(n):
        if n == 19:
            events.append(("fail", 19))
            return -12
        p = alloc(n)
        assert p > 0, (n, p)
        events.append(("alloc", n))
        return p

    def tracked_free(p, n):
        code = free(p, n)
        assert code == 0, (p, n)
        events.append(("free", n))
        return code

    interp.syscalls.update(mem_alloc=tracked_alloc, mem_free=tracked_free,
                           getpid=lambda: (events.append(("defer", 0)) or 1))
    assert interp.call("main", []) == 0
    assert events == [
        ("alloc", 3), ("alloc", 5), ("defer", 0), ("free", 5), ("free", 3),
        ("alloc", 7), ("defer", 0), ("free", 7),
        ("alloc", 2), ("fail", 19), ("alloc", 9), ("free", 2), ("free", 9),
    ], events
    assert not interp.mappings, interp.mappings

check_events(sys.stdin.read())
'''


def main():
    with tempfile.TemporaryDirectory(prefix="zincar-owned-bytes-") as tmp:
        work = Path(tmp)
        for flags in (["--safe"], ["--safe", "--opt"]):
            exe = work / "positive"
            run([CLI, "build", POSITIVE, *flags, "-o", exe])
            run([exe], want=42)
        native_cleanup = work / "cleanup-native.zcr"
        native_cleanup.write_text(CLEANUP.read_text(encoding="utf-8").replace(
            "bytes_reserve(a, 19) != -12", "bytes_reserve(a, 19) != 0"),
            encoding="utf-8")
        exe = work / "cleanup-native"
        run([CLI, "build", native_cleanup, "--safe", "--opt", "-o", exe])
        run([exe])
        if shutil.which("clang") and sys.platform != "win32":
            exe = work / "positive-llvm"
            run([CLI, "build", POSITIVE, "--safe", "--backend=llvm", "--opt", "-o", exe])
            run([exe], want=42)
        check_rejections(work)
        host = "aarch64" if sys.platform == "darwin" and platform.machine() == "arm64" else ""
        compiler = ROOT / (".build/zincar1." + host if host else ".build/zincar1")
        events = subprocess.run([sys.executable, "-I", "-B", "-c", EVENT_HOST, str(ROOT)],
                                cwd=ROOT, input=compile_ir(compiler, CLEANUP),
                                capture_output=True, text=True, timeout=180)
        assert events.returncode == 0, events.stderr
        no_owner = work / "plain.zcr"
        no_owner.write_text("fn main() i64 { return 0; }\n", encoding="utf-8")
        plain = compile_ir(compiler, no_owner)
        assert "mem_alloc" not in plain and "mem_free" not in plain
    print("OWNED BYTES PASS: native, exclusive use, early cleanup, deterministic allocation failure")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
