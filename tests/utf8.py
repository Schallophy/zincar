"""Checked, allocation-free UTF-8 via executed native and IR artifacts."""
from pathlib import Path
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path("tests/fixtures/utf8.zcr")
EXAMPLE = Path("examples/utf8-count.zcr")


def exercise(compiler, root, target, work, *, build, env=None):
    def run(command, *, cwd=root):
        return subprocess.run(command, cwd=cwd, env=env, capture_output=True, timeout=60)

    def check(command, status=0, stdout=b"", stderr=b"", *, cwd=root):
        got = run(command, cwd=cwd)
        assert (got.returncode, got.stdout, got.stderr) == (status, stdout, stderr), got

    for suffix, flags in (("", []), ("-opt", ["--opt"])):
        exe = build("utf8" + suffix, FIXTURE, *flags)
        check([exe], status=42, cwd=work)
        check([exe, "A词😀"], status=42, cwd=work)
        ir = run([compiler, FIXTURE.as_posix(), "--safe", "--emit=ir",
                  "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix(), *flags])
        assert ir.returncode == 0 and not ir.stderr, ir
        ir_path = work / ("utf8" + suffix + ".ir")
        ir_path.write_bytes(ir.stdout)
        driver = ("import importlib,sys; sys.path.insert(0,sys.argv[1]); "
                  "sys.exit(importlib.import_module('ir.interp').main(['interp.py',sys.argv[2]]))")
        check([sys.executable, "-I", "-B", "-c", driver, str(ROOT), ir_path], status=42)
        for name in (b"next", b"count"):
            function = re.search(rb"^fn mod\.utf8\." + name + rb"\(.*?(?=^fn |\Z)",
                                 ir.stdout, re.MULTILINE | re.DOTALL)
            assert function is not None, ir.stdout
            body = function.group()
            # Checked indexing retains its diagnostic write/exit paths.
            assert set(re.findall(rb"\bsyscall (\w+)", body)) <= {b"write", b"exit"}, body
            assert not re.search(rb"\b(?:store1|memcpy|memmove|mem_alloc)\b", body), body

    example = build("utf8-count", EXAMPLE, "--opt")
    for text in ("", "ASCII", "A词😀", "e\u0301", "👩\u200d💻"):
        check([example, text], stdout=f"{len(text)}\n".encode(), cwd=work)
    check([example], status=2, stderr=b"usage: utf8-count TEXT\n", cwd=work)
    if sys.platform != "win32":
        check([example, b"A\xc2"], status=1,
              stderr=b"utf8-count: invalid UTF-8 at byte offset 2\n", cwd=work)
    print("UTF-8: native and IR default/opt, checked argv example and codegen PASS", flush=True)
