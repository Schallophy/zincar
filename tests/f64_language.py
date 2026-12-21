"""First ordinary scalar f64 slice: actual native and LLVM driver entry points."""
from pathlib import Path
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DRIVER = ROOT / "bin/zincar"


def run(*args):
    return subprocess.run(args, cwd=ROOT, capture_output=True, timeout=120)


with tempfile.TemporaryDirectory(prefix="zincar-f64-language-") as directory:
    work = Path(directory)
    path = work / "case.zcr"
    exe = work / "case"
    for backend in ("native", "llvm"):
        for opt in ([], ["--opt"]):
            args = [DRIVER, "build", "--safe", f"--backend={backend}", *opt, "-o", exe]
            p = run(*args, ROOT / "tests/fixtures/f64/typed.zcr")
            assert p.returncode == 0, p
            p = run(exe, "one", "two")
            assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p
            for bits in (4890909195324358656, 9218868437227405312, 9221120237041090882):
                path.write_text(f"fn main() i64{{let n:u64={bits};return i64_from_f64(f64_from_bits(n));}}")
                p = run(*args, path)
                assert p.returncode == 0, p
                p = run(exe)
                assert p.returncode == 1 and b"i64_from_f64 out of range" in p.stderr, p
    # Target-independent bit-pattern kernel through native and LLVM, plus
    # actual f64 runtime values through the same public API.
    for backend in ("native", "llvm"):
        for index, opt in enumerate(([], ["--opt"])):
            for label, fixture in (("format", "tests/fixtures/f64/format.zcr"),
                                   ("format-runtime", "tests/fixtures/f64/format_runtime.zcr")):
                built = work / f"{label}-{backend}-{index}"
                p = run(DRIVER, "build", "--safe", f"--backend={backend}", *opt,
                        "--module-source", "lib/f64_format.zcr",
                        "-o", built, ROOT / fixture)
                assert p.returncode == 0, p
                p = subprocess.run([built], cwd=work, capture_output=True, timeout=120)
                assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), (fixture, p)

    for source in (
        "fn main() i64{let x:f64=1;return 0;}",
        "fn main() i64{let x:i64=f64_from_i64(1);return x;}",
        "fn main() i64{let x=f64_from_i64(1);if(x){return 1;}return 0;}",
        "fn main() i64{let x:f64=f64_from_i64(1)+2;return 0;}",
        "fn f(x:f64) f64{return x;} fn main() i64{f(1);return 0;}",
        "fn f(x:f64) f64{if(x==f64_from_i64(1)){return x;}} fn main() i64{return 0;}",
        "var g:f64=0; fn main() i64{return 0;}",
        "struct S{x:f64} fn main() i64{return 0;}",
        "fn main() i64{let a:[2]f64=[];return 0;}",
    ):
        path.write_text(source)
        p = run(DRIVER, "check", path)
        assert p.returncode != 0 and not p.stdout and p.stderr, (source, p)
    for intrinsic in ("f64_from_bits", "f64_to_bits", "f64_from_i64", "i64_from_f64"):
        path.write_text(f"fn {intrinsic}(n:i64) i64{{return n;}} fn main() i64{{return 0;}}")
        p = run(DRIVER, "check", path)
        assert p.returncode != 0 and not p.stdout and b"is a built-in function" in p.stderr, p
    path.write_text("fn f(x:i64) f64{switch(x){case 1{return f64_from_i64(1);}}} fn main() i64{return 0;}")
    p = run(DRIVER, "check", path)
    assert p.returncode != 0 and not p.stdout and b"f64 function may not fall through" in p.stderr, p
    path.write_text("fn main() i64{return i64_from_f64(f64_from_i64(40));}")
    for target in ("macos-x86_64",):
        p = run(DRIVER, "check", path, f"--target={target}")
        assert p.returncode != 0 and b"ordinary f64" in p.stderr, p
    p = run(DRIVER, "build", path, "--backend=llvm", "--target=windows-x86_64", "-o", exe)
    assert p.returncode and b"LLVM backend supports only" in p.stderr, p
    path.write_text('export "C" fn value() i64 { return i64_from_f64(f64_from_i64(42)); }')
    for target in ("linux-x86_64", "macos-aarch64", "windows-x86_64"):
        for backend in ("native", "llvm"):
            p = run(DRIVER, "emit-c-abi", path, f"--target={target}", f"--backend={backend}")
            assert p.returncode and not p.stdout and b"ordinary f64 requires standalone" in p.stderr, p
print("Standalone f64 type checks, runtime scalar loop and IEEE edge cases PASS")
