"""Safe byte range-copy checks across native, LLVM and IR artifacts."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import platform
import runpy
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"
_semantic_entry = None
if __name__ == "__main__" and os.environ.get("ZINCAR_TEST_INSTALLED_SEMANTICS") == "1" and os.environ.get("ZINCAR_NO_NATIVE_DISPATCH") != "1":
    _semantic_module = runpy.run_path(str(ROOT / "tests/generic_functions.py"))
    # Validate/copy before any rejection workers start. The copy is read-only in use.
    _semantic_module["semantic_driver"]()
    _semantic_entry = _semantic_module["semantic_test_argv"]
FIXTURE = ROOT / "tests/fixtures/safe-buffer.zcr"
U16_FIXTURE = ROOT / "tests/fixtures/slice-u16.zcr"


def run(args, code=0, cwd=ROOT, env=None):
    if _semantic_entry is not None and cwd == ROOT and env is None:
        args = _semantic_entry(args)
    p = subprocess.run([str(a) for a in args], cwd=cwd, env=env,
                       capture_output=True, text=True, timeout=120)
    assert p.returncode == code, (args, p.returncode, p.stdout[:1000], p.stderr[:1000])
    return p


def write(work, name, source):
    path = work / (name + ".zcr")
    path.write_text(source, encoding="utf-8")
    return path


def check_rejections(work, check_cmd=None, raw_compiler=False, cwd=ROOT, env=None):
    if check_cmd is None:
        base = [CLI, "check"]
    else:
        base = list(check_cmd)
        if raw_compiler:
            base.append("--emit=ir")
    cases = (
        ("readonly-dst", "fn main() i64 { var a:[4]u8=[]; let r:readonly u8[]=a; return slice_copy(r,0,a,0,1); }",
         "writable u8[] view"),
        ("nonbyte-dst", "fn main() i64 { var a:[2]u16=[]; return slice_copy(a,0,a,0,1); }",
         "writable u8[] view"),
        ("nonbyte-src", "fn main() i64 { var a:[4]u8=[]; var b:[2]u16=[]; return slice_copy(a,0,b,0,1); }",
         "source must be a readonly u8[] view or [N]u8 array"),
        ("str-src", 'fn main() i64 { var a:[4]u8=[]; return slice_copy(a,0,"x",0,1); }',
         "source must be a readonly u8[] view or [N]u8 array"),
        ("bool-off", "fn main() i64 { var a:[4]u8=[]; let x:bool=true; return slice_copy(a,x,a,0,1); }",
         "offset and count must be integers"),
        ("str-off", 'fn main() i64 { var a:[4]u8=[]; let x:str="1"; return slice_copy(a,x,a,0,1); }',
         "offset and count must be integers"),
        ("ptr-off", "fn main() i64 { var a:[4]u8=[]; let x:*u8=0; return slice_copy(a,x,a,0,1); }",
         "offset and count must be integers"),
        ("view-count", "fn main() i64 { var a:[4]u8=[]; let c:readonly u8[]=a; return slice_copy(a,0,a,0,c); }",
         "offset and count must be integers"),
        ("overlap-nonbyte", "fn main() i64 { var a:[2]u16=[]; var b:[4]u8=[]; return slice_overlaps(a,b); }",
         "slice_overlaps requires two byte views"),
        ("overlap-str", 'fn main() i64 { var a:[4]u8=[]; return slice_overlaps(a,"x"); }',
         "slice_overlaps requires two byte views"),
        ("overlap-ptr", "fn main() i64 { var a:[4]u8=[]; let p:*u8=0; return slice_overlaps(a,p); }",
         "slice_overlaps requires two byte views"),
        ("overlap-int", "fn main() i64 { var a:[4]u8=[]; return slice_overlaps(a,1); }",
         "slice_overlaps requires two byte views"),
    )
    def check_case(case):
        name, source, message = case
        path = write(work, name, source)
        for flags in ((), ("--safe",)):
            p = run(base + [str(path), *flags], code=1, cwd=cwd, env=env)
            assert not p.stdout and message in p.stderr, (name, flags, p.stderr)
        return name

    # First exercise the public launcher serially, so a clean standalone run
    # prepares its toolchain before concurrent read-only compiler requests.
    print("rejected", check_case(cases[0]))
    with ThreadPoolExecutor(max_workers=3) as pool:
        for name in pool.map(check_case, cases[1:]):
            print("rejected", name)


def run_ir(cwd, compiler, source, work, target=None, env=None):
    args = [str(compiler), str(source), "--safe", "--emit=ir"]
    if target is not None:
        args.append("--target=" + target)
    p = run(args, cwd=cwd, env=env)
    irfile = work / (Path(source).stem + ".ir")
    irfile.write_text(p.stdout, encoding="utf-8")
    p = run([sys.executable, "-B", "-m", "ir.interp", str(irfile)], cwd=cwd, env=env, code=42)
    print("IR interpreter", Path(source).name, "=> 42")
    return irfile


def compiler_path():
    exe = "aarch64" if sys.platform == "darwin" and platform.machine() == "arm64" else (
        "macos" if sys.platform == "darwin" else "")
    names = [".build/test/zincar1"]
    if exe:
        names.append(".build/zincar1." + exe)
    else:
        names.append(".build/zincar1")
    for rel in names:
        path = ROOT / rel
        if path.exists():
            return path
    return None


def exercise(work):
    check_rejections(work)
    fixtures = (FIXTURE, U16_FIXTURE)
    for fixture in fixtures:
        exe = work / fixture.stem
        for flags in ((), ("--safe",), ("--safe", "--opt")):
            run([CLI, "build", fixture, *flags, "-o", exe])
            run([exe], code=42)
        print("native default/checked/optimized", fixture.name, "=> 42")

    if shutil.which("clang") and sys.platform != "win32":
        for fixture in fixtures:
            exe = work / (fixture.stem + "-llvm")
            for flags in (("--safe", "--backend=llvm"), ("--safe", "--backend=llvm", "--opt")):
                run([CLI, "build", fixture, *flags, "-o", exe])
                run([exe], code=42)
            print("LLVM default/optimized", fixture.name, "=> 42")

    cc = compiler_path()
    assert cc is not None, "IR check needs .build/test/zincar1 (run the test suite first)"
    for fixture in fixtures:
        run_ir(ROOT, cc, fixture, work)


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="zincar-safe-buffer-") as directory:
        exercise(Path(directory))
        print("Safe buffer slice_copy/slice_overlaps: checks passed")
