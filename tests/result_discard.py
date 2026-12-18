"""Explicit Result discard and its nominal/ownership boundary."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path("tests/fixtures/result-discard-explicit.zcr")
IMPORT = 'import "std:result";\n'
SCALAR = ("fn action() result::Result<i64,i64> { "
          "return result::Result<i64,i64>.Err(-7); }\n")
OWNED = ("fn action() result::Result<Text,i64> { let t = text(); "
         "return result::Result<Text,i64>.Ok(t); }\n")
MAIN = "fn main() i64 { %s return 42; }\n"
DRIVER = ("import runpy, sys; sys.path.insert(0, sys.argv.pop(1)); "
          "runpy.run_module('ir.interp', run_name='__main__')")


def exercise(compiler, root, target, work, *, build, env=None):
    def run(args, cwd=work):
        return subprocess.run(args, cwd=cwd, env=env, capture_output=True, timeout=90)

    def compile_ir(src, *flags):
        return run([compiler, src.as_posix(), "--safe", "--emit=ir",
                    "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix(), *flags],
                   cwd=root)

    for name, flags in (("result-discard", ()), ("result-discard-opt", ("--opt",))):
        p = run([build(name, FIXTURE, *flags)])
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p
        compiled = compile_ir(FIXTURE, *flags)
        assert (compiled.returncode, compiled.stderr) == (0, b""), compiled
        output = work / (name + ".ir")
        output.write_bytes(compiled.stdout)
        p = run([sys.executable, "-I", "-B", "-c", DRIVER, str(ROOT), output])
        assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), p

    nominal = "enum Result<T,E> { Ok(T), Err(E) }\n"
    fake = "fn action() Result<i64,i64> { return Result<i64,i64>.Err(-7); }\n"
    cases = (
        ("too-few", MAIN % "discard();", b"discard requires exactly one argument"),
        ("too-many", IMPORT + SCALAR + MAIN % "discard(action(), action());",
         b"discard requires exactly one argument"),
        ("plain-int", MAIN % "discard(42);", b"discard requires a non-owning standard Result"),
        ("option", 'import "std:option";\n' + MAIN % "discard(option::Option<i64>.None());",
         b"discard requires a non-owning standard Result"),
        ("same-name", nominal + fake + MAIN % "discard(action());",
         b"discard requires a non-owning standard Result"),
        ("owned", IMPORT + OWNED + MAIN % "discard(action());", b"cannot discard owning Result<Text,E>"),
        ("not-expression", IMPORT + SCALAR + MAIN % "let value = discard(action());",
         b"discard is only valid as an expression statement"),
        ("no-default-change", IMPORT + SCALAR + MAIN % "action();", None),
        ("ordinary-function", "fn discard(value:i64) i64 { return value; }\n" +
         MAIN % "if (discard(41) != 41) { return 1; } discard(3);", None),
        ("standalone-match", IMPORT + SCALAR + MAIN %
         "match (action()) { case Ok(_) {} }", b"missing match arm Err"),
        ("let-underscore", IMPORT + SCALAR + MAIN %
         "let _ = action(); let _ = action();", b"variable _ duplicate definition"),
    )
    for label, contents, diagnostic in cases:
        source = work / ("result-discard-" + label + ".zcr")
        source.write_text(contents, encoding="utf-8")
        compiled = compile_ir(source)
        if diagnostic is None:
            assert (compiled.returncode, compiled.stderr) == (0, b""), (label, compiled)
            output = source.with_suffix(".ir")
            output.write_bytes(compiled.stdout)
            p = run([sys.executable, "-I", "-B", "-c", DRIVER, str(ROOT), output])
            assert (p.returncode, p.stdout, p.stderr) == (42, b"", b""), (label, p)
        else:
            assert compiled.returncode != 0 and diagnostic in compiled.stderr, (label, compiled)
