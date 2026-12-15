"""Run standalone startup Args under the real POSIX and Intel object launchers."""
import argparse
import pathlib
import subprocess
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"


def run(argv, cwd, status=0, stdin=None):
    child = subprocess.run(argv, cwd=cwd, input=stdin, capture_output=True, timeout=30)
    assert child.returncode == status, (argv[:8], child.returncode, child.stdout, child.stderr)
    return child


def intel_rosetta():
    # Run each Intel-only image explicitly under Rosetta. The tools
    # themselves remain native ARM64; no translated toolchain rebuild.
    cc = ROOT / ".build/test/zincar1"
    fixture = ROOT / "tests/fixtures/startup-args.zcr"
    with tempfile.TemporaryDirectory(prefix="zincar Intel startup args ") as d:
        work = pathlib.Path(d)
        for name, flags, opt in (("plain", [], "0"), ("opt", ["--opt"], "2")):
            app = work / ("legacy-" + name)
            run([CLI, "build", fixture, "--target=macos-x86_64", "-o", app, "--safe", *flags], ROOT)
            assert run(["arch", "-x86_64", app, "with space", ""], work).stdout == b"with space\n"

            emit = [cc, fixture, "--target=macos-x86_64", "--stdlib-root=" + str(ROOT / "lib"),
                    "--safe", *flags]
            asm = work / ("opt-in-" + name + ".s")
            asm.write_bytes(run([*emit, "--emit=macho-intel-asm"], ROOT).stdout)
            app = work / ("opt-in-" + name)
            run(["xcrun", "clang", "-arch", "x86_64", "-nostartfiles",
                 "-Wl,-e,_zincar_dyld_start", asm, "-o", app], work)
            run(["codesign", "--sign", "-", "--force", app], work)
            assert run(["arch", "-x86_64", app, "with space", ""], work).stdout == b"with space\n"

            ir = work / ("llvm-" + name + ".ll")
            ir.write_bytes(run([*emit, "--emit=llvm"], ROOT).stdout)
            app = work / ("llvm-" + name)
            run(["xcrun", "clang", "-arch", "x86_64", "-O" + opt, ir, "-o", app], work)
            assert run(["arch", "-x86_64", app, "with space", ""], work).stdout == b"with space\n"
    print("startup Args: Intel legacy, opt-in LC_MAIN, and LLVM plain/opt under Rosetta")


def main(with_llvm, llvm_only):
    with tempfile.TemporaryDirectory(prefix="zincar startup args ") as d:
        work = pathlib.Path(d)
        app = work / "args app"
        fixture = ROOT / "tests/fixtures/startup-args.zcr"
        modes = [] if llvm_only else [[], ["--opt"]]
        if with_llvm or llvm_only:
            modes += [["--backend=llvm"], ["--backend=llvm", "--opt"]]
        large = work / "many.zcr"
        body = (
            'if (args::count() != 2501) { return 2; }\n'
            'if (args::get(2500) != "last") { return 3; }\n'
            'if (args::get(2147483647) != 0 || args::get(-2147483647) != 0) { return 4; }\n'
        )
        for flags in modes:
            run([CLI, "build", fixture, "-o", app, "--safe", *flags], work)
            assert run([app, "with space", ""], work).stdout == b"with space\n"
            for legacy in (False, True):
                signature = "hp, sp" if legacy else ""
                raw_check = "unsafe { if (get64(sp) != 2501) { return 5; } }\n" if legacy else ""
                large.write_text(
                    'import "std:args";\n'
                    f'fn main({signature}) i64 {{\n{raw_check}{body}return 42;\n}}\n'
                )
                run([CLI, "build", large, "-o", app, "--safe", *flags], work)
                run([app, *(["a"] * 2499), "last"], work, 42)
        negative = work / "negative.zcr"
        negative.write_text('import "std:args";\nfn main() i64 { return len(args::get(12345, 0)); }\n')
        error = run([CLI, "build", negative, "-o", app, "--safe"], work, 1)
        assert b"requires 1 arguments" in error.stderr
        negative.write_text('fn main() i64 { return __zcr_args_snapshot(); }\n')
        error = run([CLI, "build", negative, "-o", app, "--safe"], work, 1)
        assert b"raw built-in" in error.stderr
        negative.write_text('export "C" fn entry() i64 { unsafe { return get64(__zcr_args_snapshot()); } }\n')
        for target in ("linux-x86_64", "macos-aarch64", "windows-x86_64"):
            for mode in ("native", "llvm"):
                error = run([CLI, "emit-c-abi", negative, "--target=" + target, "--backend=" + mode,
                             "--safe"], work, 1)
                assert not error.stdout and b"trusted startup arguments" in error.stderr
        for target in ("linux-x86_64", "macos-x86_64", "macos-aarch64"):
            run([CLI, "check", fixture, "--target=" + target, "--safe"], work)
        run([CLI, "check", fixture, "--target=windows-x86_64", "--safe"], work)
        # Windows LLVM may emit hosted C ABI objects but cannot link a
        # standalone executable, whether or not Args is referenced.
        original = app.read_bytes()
        error = run([CLI, "build", fixture, "--target=windows-x86_64", "--backend=llvm",
                     "--safe", "-o", app], work, 2)
        assert b"LLVM backend supports only" in error.stderr and app.read_bytes() == original
        windows = work / "args.exe"
        run([CLI, "build", fixture, "--target=windows-x86_64", "--safe", "-o", windows], work)
        assert windows.read_bytes().startswith(b"MZ")
    print("startup Args: named safe standalone API, legacy coexistence, bounds and hosted rejection")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--llvm", action="store_true", help="also run hosted-toolchain LLVM executable paths")
    p.add_argument("--llvm-only", action="store_true", help="run only LLVM, plus capability and PE checks")
    p.add_argument("--intel-rosetta", action="store_true", help="exercise Intel native and LLVM images under installed Rosetta")
    args = p.parse_args()
    if args.intel_rosetta:
        intel_rosetta()
    else:
        main(args.llvm, args.llvm_only)
