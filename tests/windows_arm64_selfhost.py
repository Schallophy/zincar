"""Windows ARM64 bootstrap experiment; all Windows tool processes are native."""
import argparse
from pathlib import Path
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tests"))
sys.path.insert(0, str(ROOT))
from python_windows_arm64 import assert_native_windows, check_pe
from cc.windows_aarch64_link import link

SOURCES = (("zincar1", "compiler/main.zcr"), ("zincar-as", "compiler/as.zcr"))
TARGET = "--target=windows-aarch64"
RUNTIME = ROOT / "cc/back/windows_aarch64_runtime.s"


def run(argv, expected=0, *, cwd=ROOT):
    p = subprocess.run(argv, cwd=cwd, capture_output=True, timeout=300)
    if p.returncode != expected or p.stderr:
        raise RuntimeError(f"{argv[0]}: exit {p.returncode}: {p.stderr.decode(errors='replace')}")
    return p.stdout


def build(out):
    out.mkdir(parents=True, exist_ok=True)
    for name, src in SOURCES:
        exe = out / (name + ".exe")
        run([sys.executable, "-B", ROOT / "bin/zincar", "build", src, TARGET, "-o", exe])
        check_pe(exe.read_bytes(), True)
    print("Windows ARM64 first-generation source artifacts linked (not executed)")


def native(out):
    assert_native_windows()
    compiler = out / "zincar1.exe"
    assembler = out / "zincar-as.exe"
    for exe in (compiler, assembler):
        check_pe(exe.read_bytes(), True)
    runtime = RUNTIME.read_text(encoding="utf-8")

    def compile_with(host, src, exe, *, file_io=True):
        asm = run([host, src, TARGET, "--emit=coff-asm",
                   "--source-cwd=" + ROOT.as_posix(),
                   "--stdlib-root=" + (ROOT / "lib").as_posix()])
        link(asm.decode("ascii") + runtime, exe, stack=32 * 1024**2)
        # The tiny no-I/O sample need not import CreateFileW. Compiler,
        # assembler and separate AOT fixture must pass the full import check.
        check_pe(exe.read_bytes(), generated=file_io)
        return asm

    with tempfile.TemporaryDirectory(prefix="native Zincar ARM64 ") as d:
        work = Path(d)
        gen2 = work / "zincar2.exe"
        gen3 = work / "zincar3.exe"
        src2 = compile_with(compiler, "compiler/main.zcr", gen2)
        src3 = compile_with(gen2, "compiler/main.zcr", gen3)
        assert src2 == src3, "generations two and three disagree on compiler assembly"
        assert gen2.read_bytes() == gen3.read_bytes(), "generations two and three disagree on PE"
        as2 = work / "zincar-as2.exe"
        compile_with(gen3, "compiler/as.zcr", as2)

        # Our assembler does not yet produce ARM64 COFF. Running both
        # native assembler generations on an existing target still proves
        # that the assembler processes themselves are ARM64, not emulated.
        fixture = work / "roundtrip.cas"
        fixture.write_bytes(run([gen3, "examples/hello.zcr", "--target=linux-x86_64"]))
        image = run([assembler, fixture, "--target=linux-x86_64"], cwd=work)
        assert image[:4] == b"\x7fELF"
        assert image == run([as2, fixture, "--target=linux-x86_64"], cwd=work)

        example = work / "check.zcr"
        example.write_text("fn main() i64 { return 42; }\n", encoding="ascii")
        exe = work / "check.exe"
        compile_with(gen3, example, exe, file_io=False)
        assert not run([exe], expected=42, cwd=work)

        io_exe = work / "io.exe"
        compile_with(gen3, "tests/fixtures/windows-arm64-aot.zcr", io_exe)
        output = work / "文件 with spaces.txt"
        append = work / "append.txt"
        scratch = work / "delete.txt"
        p = subprocess.run([io_exe, "", "测试", output, append, scratch],
                           cwd=work, capture_output=True, timeout=30)
        assert (p.returncode, p.stdout, p.stderr) == (42, b"firstsecond", b"arm64 ready"), p
        assert output.read_bytes() == b"firstsecond"
        assert append.read_bytes() == b"append"
        assert not scratch.exists()

    print("WINDOWS ARM64 SELFHOST PASS: native generations, assembler and executable")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=("build", "native"))
    parser.add_argument("artifacts", type=Path)
    args = parser.parse_args()
    (build if args.mode == "build" else native)(args.artifacts.resolve())


if __name__ == "__main__":
    main()
