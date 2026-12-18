"""Opt-in language migration preflight; not part of the default test gate."""
import argparse
from pathlib import Path
import platform
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
IMPORT = 'import "std:result";\n'
SCALAR = ("fn action() result::Result<i64,i64> { "
          "return result::Result<i64,i64>.Err(-7); }\n")
OWNED = ("fn action() result::Result<Text,i64> { let t = text(); "
         "return result::Result<Text,i64>.Ok(t); }\n")
MAIN = "fn main() i64 { %s return 42; }\n"


def run(*argv):
    return subprocess.run(argv, cwd=ROOT, capture_output=True, timeout=120)


def host_target():
    arch = platform.machine().lower()
    arch = {"amd64": "x86_64", "arm64": "aarch64"}.get(arch, arch)
    system = {"darwin": "macos", "win32": "windows"}.get(sys.platform, sys.platform)
    return system + "-" + arch


def verify_status(p, expected):
    assert (p.returncode, p.stdout, p.stderr) == (expected, b"", b""), p


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--compiler", type=Path, required=True,
                        help="source-installed compiler used for direct IR checks")
    parser.add_argument("--compiler-flag", action="append", default=[],
                        help="extra direct compiler flag (repeat as --compiler-flag=FLAG)")
    parser.add_argument("--expect-implicit", choices=("accepted", "rejected"), default="accepted")
    parser.add_argument("--discard-diagnostic",
                        help="expected diagnostic fragment when --expect-implicit=rejected")
    args = parser.parse_args()
    if args.expect_implicit == "rejected" and not args.discard_diagnostic:
        parser.error("--expect-implicit=rejected requires --discard-diagnostic")
    compiler = args.compiler.resolve(strict=True)
    target = "--target=" + host_target()
    cli = [ROOT / "bin" / "zincar"]
    if sys.platform == "win32":
        cli = ["cmd", "/d", "/c", ROOT / "bin" / "zincar.cmd"]

    def ir(source, *flags):
        return run(compiler, source.relative_to(ROOT).as_posix(), "--safe", "--emit=ir",
                   target, "--stdlib-root=" + (ROOT / "lib").as_posix(), *args.compiler_flag, *flags)

    with TemporaryDirectory(prefix="result-discard-", dir=ROOT / ".build") as tmp:
        work = Path(tmp)
        fixture = ROOT / "tests/fixtures/result-discard.zcr"
        for name, flags in (("plain", ()), ("opt", ("--opt",))):
            exe = work / (name + (".exe" if sys.platform == "win32" else ""))
            verify_status(run(*cli, "build", fixture.relative_to(ROOT).as_posix(),
                              "--safe", *flags, "-o", exe.relative_to(ROOT).as_posix()), 0)
            verify_status(run(exe), 42)
            compiled = ir(fixture, *flags)
            assert (compiled.returncode, compiled.stderr) == (0, b""), compiled
            output = work / (name + ".ir")
            output.write_bytes(compiled.stdout)
            verify_status(run(sys.executable, "-B", "-m", "ir.interp", output), 42)
            print(f"RESULT PREFLIGHT exhaustive-discard: native and IR {name} passed")

        cases = (
            ("implicit-std-result", IMPORT + SCALAR + MAIN % "action();",
             args.discard_diagnostic.encode("utf-8") if args.expect_implicit == "rejected" else None),
            ("underscore-is-binding", IMPORT + SCALAR + MAIN %
             "let _ = action(); match (_) { case Ok(_) { return 1; } case Err(_) {} }", None),
            ("duplicate-underscore-binding", IMPORT + SCALAR +
             MAIN % "let _ = action(); let _ = action();", b"variable _ duplicate definition"),
            ("ordinary-scalar", "fn value() i64 { return -7; }\n" + MAIN % "value();", None),
            ("user-result", "enum Result { Ok(i64), Err(i64) }\n"
             "fn value() Result { return Result.Err(-7); }\n" + MAIN % "value();", None),
            ("nonexhaustive-result", IMPORT + SCALAR +
             MAIN % "match (action()) { case Ok(_) { return 1; } }", b"missing match arm Err"),
            ("owned-result-statement", IMPORT + OWNED + MAIN % "action();", b"consume Result<Text,E>"),
            ("owned-result-discard", IMPORT + OWNED + MAIN % "let _ = action();",
             b"consume Result<Text,E>"),
        )
        for name, code, diagnostic in cases:
            source = work / (name + ".zcr")
            source.write_text(code, encoding="utf-8")
            p = ir(source)
            if diagnostic is None:
                assert (p.returncode, p.stderr) == (0, b""), (name, p)
            else:
                assert p.returncode != 0 and diagnostic in p.stderr, (name, p)
            print(f"RESULT PREFLIGHT {name}: {'rejected' if diagnostic else 'accepted'}")


if __name__ == "__main__":
    main()
