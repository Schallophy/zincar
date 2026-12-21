"""Checked portable path byte semantics through native, IR and installed script entrypoints."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
ARGV = ["C:/\u8bcd", "n.😀"]
EXPECTED = "C:/\u8bcd\\n.😀".encode("utf-8")


def exercise(compiler, root, target, fixture, work, *, build, cli, env=None):
    def run(command, *, cwd=root, data=None):
        return subprocess.run(command, cwd=cwd, env=env, input=data,
                              capture_output=True, timeout=60)

    def check(got, expected):
        actual = got.returncode, got.stdout, got.stderr
        assert actual == expected, (got.args, actual)

    for suffix, flags in (("", []), ("-opt", ["--opt"])):
        exe = build("path-bytes" + suffix, fixture, *flags)
        check(run([exe], cwd=work), (42, b"", b""))
        check(run([exe, *ARGV], cwd=work), (42, EXPECTED, b""))
        ir = run([compiler, fixture.as_posix(), "--safe", "--emit=ir",
                  "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix(),
                  "--module-source=lib/path_bytes.zcr", *flags])
        assert ir.returncode == 0 and not ir.stderr, ir
        path = work / ("path-bytes" + suffix + ".ir")
        path.write_bytes(ir.stdout)
        driver = ("import importlib,sys; sys.path.insert(0,sys.argv[1]); "
                  "sys.exit(importlib.import_module('ir.interp').main(['interp.py',sys.argv[2]]))")
        check(run([sys.executable, "-I", "-B", "-c", driver, str(ROOT), path]), (42, b"", b""))
    if cli is not None:
        checked = run([*cli, "check", fixture, "--safe",
                       "--module-source", "lib/path_bytes.zcr"])
        check(checked, (0, b"", b""))
    print("Safe paths: POSIX/Windows lexical cases, no partial writes, native/IR default+opt PASS", flush=True)
