"""Focused Nova script/diagnostics acceptance via Zincar's public CLI."""
from pathlib import Path
import os
import platform
import re
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
DRIVER = (sys.executable, "-I", "-B", ROOT / "bin" / "zincar")
SOURCES = {
    "text-join": ROOT / "examples" / "text-join.zcr",
    "line-filter": ROOT / "experiments" / "line-reader" / "line-filter.zcr",
    "jsonl-active": ROOT / "examples" / "jsonl-active.zcr",
}

DIAGNOSTICS = (
    ("assignment", "fn main() i64 {\n    let count = 1\n    counter = count + 1\n    return count\n}\n",
     3, b"undefined variable counter"),
    ("same-line", "fn main() i64 {\n    var value = 1 value = 2\n    return value\n}\n",
     2, b"Expected ';'"),
    ("unsafe-context", "fn main() i64 {\n    let buffer = alloc(64)\n    return buffer == 0\n}\n",
     2, b"raw built-in requires an unsafe context"),
)


def run(args, work, data=b"", timeout=30):
    return subprocess.run(args, cwd=work, input=data, capture_output=True, timeout=timeout)


def exact(p, status, output=b"", error=b""):
    got = (p.returncode, p.stdout, p.stderr)
    want = (status, output, error)
    if got != want:
        raise AssertionError(
            p.args, [got[0], got[1][:200], len(got[1]), got[2]],
            [want[0], want[1][:200], len(want[1]), want[2]],
        )


def runtime_examples(exes, work):
    join = exes["text-join"]
    exact(run([join], work), 0, b"\n")
    exact(run([join, "--", "a b", "", "\u96ea😀"], work), 0, "-- a b  \u96ea😀\n".encode())
    if os.name == "posix":
        exact(run([join, "good", b"\xff", "must-not-appear"], work), 2,
              error=b"text-join: invalid UTF-8 argument\n")

    line_filter = exes["line-filter"]
    # CR is the final byte of the reader's first 8192-byte scratch buffer.
    first = b"hit" + b"x" * 8188
    data = first + b"\r\nignore\r\nhit\x00\xff"
    expected = first + b"\nhit\x00\xff\n"
    source = work / "input with spaces"
    source.write_bytes(data)
    exact(run([line_filter, "hit", source.name], work, b"ignored stdin"), 0, expected)
    exact(run([line_filter, "hit", "-"], work, data), 0, expected)
    assert source.read_bytes() == data
    failed = b"none\r\nhit\r\nhit!!\r\nhit\n"
    exact(run([line_filter, "--max-line-bytes", "4", "hit"], work, failed), 1, b"hit\n",
          b"line-filter: line 3: input line exceeds byte limit\n")

    jsonl = exes["jsonl-active"]
    good = b' {"act\\u0069ve":false, "nested":{"active":false},"n":1e+09} '
    changed = good.replace(b"false", b"true", 1) + b"\n"
    exact(run([jsonl, "-"], work, good + b"\r\n{}"), 0, changed + b'{"active":true}\n')
    # The parser reports BYTE columns, not character counts. U+96EA occupies
    # three UTF-8 bytes, so the closing brace is byte 8, not character 6.
    invalid = '{"\u96ea":}'.encode()
    source.write_bytes(good + b"\r\n" + invalid + b"\r\n{}\n")
    p = run([jsonl, source.name], work, b"ignored stdin")
    assert (p.returncode, p.stdout) == (1, changed), (p.returncode, p.stdout, p.stderr)
    assert re.fullmatch(rb"jsonl-active: line 2, byte column 8: [^\n]+\n", p.stderr), p.stderr


def diagnostic_examples(work, flags):
    for name, source, line, fragment in DIAGNOSTICS:
        path = work / (name + ".zcr")
        path.write_bytes(source.encode())
        p = run([*DRIVER, "check", path, "--safe", *flags], work, timeout=120)
        site = re.compile(rb"(?:^|[\r\n])[^\r\n]*" + re.escape(os.fsencode(path.name))
                          + rb":" + str(line).encode() + rb"(?::[0-9]+)?:")
        assert p.returncode != 0 and not p.stdout and site.search(p.stderr) and fragment in p.stderr, p
        if name == "unsafe-context":
            assert b"unsafe {" in p.stderr, p.stderr

    # An unlisted local module points to the use directive, not a guessed file.
    path = work / "bad-use.zcr"
    path.write_bytes(b'use std.io\nuse absent\n\nfn main() i64 { return 0; }\n')
    p = run([*DRIVER, "check", path, "--safe", *flags], work, timeout=120)
    assert p.returncode != 0 and not p.stdout, p
    assert b"bad-use.zcr:2:1: error: unknown local module in use directive" in p.stderr, p.stderr


def main():
    with tempfile.TemporaryDirectory(prefix="nova-scripts-") as directory:
        work = Path(directory)
        for flags in ((), ("--opt",)):
            exes = {}
            for name, source in SOURCES.items():
                safe_mode = "opt" if flags else "plain"
                binary = work / (name + "-" + safe_mode + (".exe" if os.name == "nt" else ""))
                modules = []
                if name in ("line-filter", "jsonl-active"):
                    modules = ["--module-source", str(ROOT / "lib" / "decimal.zcr"),
                               "--module-source", str(ROOT / "lib" / "line_reader.zcr")]
                p = run([*DRIVER, "build", source, "--safe", *flags, *modules,
                         "-o", binary], work, timeout=120)
                assert p.returncode == 0, p
                exes[name] = binary
            runtime_examples(exes, work)
            diagnostic_examples(work, flags)
    print(f"NOVA DAILY SCRIPTS PASS: --safe / --safe --opt on {platform.system()} {platform.machine()}")


if __name__ == "__main__":
    main()
