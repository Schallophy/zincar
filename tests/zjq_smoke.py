"""Integration smoke through the public Zincar and zjq CLIs."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
ZINCAR = ROOT / "bin/zincar"
EXAMPLE = ROOT / "experiments/real-project"

def matches(actual, expected, title):
    if actual != expected:
        raise AssertionError(f"{title}: wanted {expected!r}, got {actual!r}")
    print(f"PASS: {title}")

def exercise(exe, cwd, temp, label, env=None):
    def run(*args, stdin=None):
        return subprocess.run([exe, *args], cwd=cwd, env=env, input=stdin,
                              capture_output=True, timeout=15)

    def output(*args, stdin=None):
        result = run(*args, stdin=stdin)
        result.check_returncode()
        return result.stdout

    matches(output("-c", "-q", ".a[1].b", "-", stdin=b'{"a":[1,{"b":"x"}]}'),
            b'"x"\n', f"{label}: stdin query")
    sample = temp / "\u6709 \u7a7a\u683c.json"
    sample.write_bytes('{"greeting":"\u4f60\u597d","total":3}'.encode())
    matches(output("-c", "-q", ".greeting", sample), '"\u4f60\u597d"\n'.encode(),
            f"{label}: Unicode filename")
    matches(output("-c", stdin=b"{}"), b"{}\n", f"{label}: compact format")
    exact = b"0" + b" " * 262143
    matches(output("-c", stdin=exact), b"0\n", f"{label}: accepts exact-limit stdin")
    over = run("-c", stdin=exact + b" ")
    matches((over.returncode, over.stdout, over.stderr),
            (2, b"", b"zjq: input too large (max 262144 bytes)\n"),
            f"{label}: rejects oversized stdin without truncation")
    sample.write_bytes(exact)
    matches(output("-c", sample), b"0\n", f"{label}: accepts exact-limit file")
    sample.write_bytes(exact + b" ")
    over = run("-c", sample)
    matches((over.returncode, over.stdout, over.stderr),
            (2, b"", b"zjq: input too large (max 262144 bytes)\n"),
            f"{label}: rejects oversized file without truncation")
    malformed = run("-c", stdin=b'{"key":')
    matches((malformed.returncode, malformed.stdout, malformed.stderr),
            (1, b"", b"zjq: parse error at offset 7: unexpected end of input\n"),
            f"{label}: malformed JSON preserves offset and message")
    matches(output("-c", stdin=b"null"), b"null\n", f"{label}: JSON null is a successful parse")
    absent_query = run("-q", stdin=b"{}")
    matches((absent_query.returncode, absent_query.stdout, absent_query.stderr),
            (2, b"", b"usage: zjq [-c] [-p] [-q PATH] [FILE]\n"),
            f"{label}: -q requires a following argument")
    matches(output("-c", "-q", "", stdin=b"{}"), b"{}\n",
            f"{label}: an explicitly empty query is not a missing argument")
    missing = run("-c", "-q", ".missing", stdin=b"{}")
    matches((missing.returncode, missing.stdout, missing.stderr),
            (3, b"", b"zjq: path not found: .missing\n"), f"{label}: missing path exits 3")
    matches(output("-c", "-q", ".key", stdin=b'{"key":null}'), b"null\n",
            f"{label}: a found null is not a missing path")
    invalid = run("-c", "-q", ".key[", stdin=b'{"key":[]}')
    matches((invalid.returncode, invalid.stdout, invalid.stderr),
            (2, b"", b"zjq: invalid path: .key[\n"), f"{label}: invalid path exits 2")


def module_flags(cwd):
    root = "" if Path(cwd).resolve() == EXAMPLE.resolve() else "experiments/real-project/"
    return ["--module-source", root + "jsonparse.zcr",
            "--module-source", root + "jsonchars.zcr"]


def checked_build(command, source, output, cwd, env=None, check=True, modules=()):
    module_args = [arg for module in modules for arg in ("--module-source", module)]
    return subprocess.run([*command, source, "--safe", *module_args, "-o", output], cwd=cwd, env=env,
                          check=check, capture_output=not check, timeout=90)

def assert_checked_build(command, cwd, temp, label, env=None):
    # Use the same build entry as the validator. An unrelated build failure
    # cannot satisfy the explicit checker diagnostic below.
    source = temp / "unchecked-allocation.zcr"
    source.write_bytes(b"fn main() i64 { let buf: readonly u8[] = alloc(8); return len(buf); }\n")
    output = temp / "unexpected-safe.exe"
    if cwd == temp:
        source = source.name
        out_arg = output.name
    else:
        out_arg = output
    result = checked_build(command, source, out_arg, cwd, env=env, check=False)
    if (result.returncode == 0 or output.exists()
            or b"alloc requires an unsafe context" not in result.stderr):
        raise AssertionError(f"{label}: expected --safe allocation diagnostic: {result.stderr!r}")
    print(f"PASS: {label}: checked build rejects unmarked allocation")

def exercise_lint(exe, cwd, temp, label, env=None):
    sample = temp / "\u8981\u68c0\u67e5.json"

    def run_lint(*args):
        r = subprocess.run([exe, *args], cwd=cwd, env=env, capture_output=True, timeout=15)
        return r.returncode, r.stdout, r.stderr

    def lint(data):
        sample.write_bytes(data)
        return run_lint(sample)

    matches(run_lint(), (2, b"", b"usage: zjsonlint FILE\n"), f"{label}: lint requires a file")
    missing = temp / "missing.json"
    matches(run_lint(missing),
            (2, b"", b"zjsonlint: cannot read JSON file: " + str(missing).encode() + b"\n"),
            f"{label}: lint reports a missing file")
    matches(lint(b'{"a":[1,true]}'), (0, b"", b""), f"{label}: lint valid document")
    matches(lint(b""), (1, b"", b"zjsonlint: parse error at offset 0: unexpected end of input\n"),
            f"{label}: lint empty file is a parse error")
    matches(lint(b"0" + b" " * 262144),
            (2, b"", b"zjsonlint: cannot read JSON file: " + str(sample).encode() + b"\n"),
            f"{label}: lint distinguishes read limit from parse error")
    matches(lint(b"{} []"), (1, b"", b"zjsonlint: parse error at offset 3: trailing data\n"),
            f"{label}: lint rejects a second root with exact byte offset")


def warm_without_seed_interpreter(temp):
    exe = temp / "generated zjq"
    source = "experiments/real-project/zjq.zcr"
    command = [ZINCAR, "build", source, "--raw", *module_flags(ROOT), "-o", exe]
    subprocess.run(command, cwd=ROOT, check=True)

    empty_path = temp / "no interpreters"
    empty_path.mkdir()
    env = os.environ.copy()
    env.pop("PY", None)
    env["PATH"] = str(empty_path)
    # Explicit module sources bypass executable caching by specification;
    # still prove the installed toolchain rebuilds without a seed interpreter.
    subprocess.run([sys.executable, *command], cwd=ROOT, env=env, check=True)
    query = subprocess.run([exe, "-c", "-q", ".n", "-"], cwd=ROOT, env=env,
                           input=b'{"n":42}\n', capture_output=True, check=True)
    matches(query.stdout, b"42\n", "installed toolchain compiles explicit module sources without a seed interpreter")


def main():
    with TemporaryDirectory(prefix="zincar-zjq-smoke-") as tmp:
        temp = Path(tmp)
        command = [ZINCAR, "build"]
        assert_checked_build(command, ROOT, temp, "root")
        warm_without_seed_interpreter(temp)
        for label, cwd, source in (
            ("root", ROOT, "experiments/real-project/zjq.zcr"),
            ("subdirectory", EXAMPLE, "zjq.zcr"),
        ):
            exe = temp / f"zjq-{label}"
            subprocess.run([ZINCAR, "build", source, "--raw", *module_flags(cwd), "-o", exe],
                           cwd=cwd, check=True)
            exercise(exe, cwd, temp, label)
            lint = temp / f"zjsonlint-{label}"
            lint_src = Path(source).with_name("zjsonlint.zcr")
            checked_build(command, lint_src, lint, cwd,
                          modules=module_flags(cwd)[1::2])
            exercise_lint(lint, cwd, temp, label)

if __name__ == "__main__":
    main()
