"""Deterministic safe JSON Lines CLI smoke and standard-library oracle."""
import argparse
import json
import random
import subprocess
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "experiments/real-project/zjsonl.zcr"
CAP = 262144
KEYS = ("lines valid blank invalid too_long null boolean number string array object").split()


def reference(source):
    result = dict.fromkeys(KEYS, 0)
    rows = source.split(b"\n")
    if rows[-1] == b"":
        rows.pop()
    def nonfinite(value):
        raise ValueError(value)
    for row in rows:
        result["lines"] += 1
        if len(row) > CAP:
            result["too_long"] += 1
        elif not row.strip(b" \t\r"):
            result["blank"] += 1
        else:
            try:
                value = json.loads(row.decode("utf-8"), parse_constant=nonfinite)
            except (ValueError, UnicodeDecodeError):
                result["invalid"] += 1
                continue
            key = {type(None): "null", bool: "boolean", int: "number", float: "number",
                   str: "string", list: "array", dict: "object"}[type(value)]
            result["valid"] += 1
            result[key] += 1
    return result


def exercise(exe):
    rng = random.Random(874)
    choices = [None, False, True, -12, 1.23, 2.1e-40, {"é": 2}, ["🙂"], "", "a\nb"]
    random_rows = b"\n".join(json.dumps(rng.choice(choices), ensure_ascii=bool(i % 2))
                                .encode("utf-8") for i in range(1200))
    exact = b'"' + b"x" * (CAP - 2) + b'"'
    dense = b"{" + b'"":0,' * ((CAP - 6) // 5) + b'"":0}'
    oversized = b'"' + b"y" * (CAP - 1) + b'"'
    # Force markers just either side of the 32 KiB input refill boundary.
    refill = b'"' + b"a" * (32768 - 2) + b'"\ntrue\n'
    cases = [
        b"", b" \t\r\n\n", b"null", b"null\n", b"true\r\nfalse\r\n",
        b"{}\n[]\n\"x\"\n1.1\n-0.4e+12\n2E-9\n1e9999",
        b"1.\n01\n1e\n1e+\n-]\nNaN\nInfinity\n[1,]\n{}\x00\n",
        b'"\x80"\n"\xc0\x80"\n"\xed\xa0\x80"\n"\xf4\x90\x80\x80"\n"\xe2\x82"',
        refill, exact, exact + b"\nnull", dense, b"[" * 255 + b"0" + b"]" * 255,
        oversized, oversized + b"\nfalse", b"  \n" + oversized + b"\n\n" + exact,
        random_rows, b"[[]]\n" + random_rows + b"\n",
    ]
    for source in cases:
        expected = reference(source)
        p = subprocess.run([exe], input=source, capture_output=True, timeout=60)
        status = int(bool(expected["invalid"] or expected["too_long"]))
        out = (json.dumps(expected, separators=(",", ":")) + "\n").encode()
        assert (p.returncode, p.stdout, p.stderr) == (status, out, b""), (
            len(source), source[:100], p.returncode, p.stdout, p.stderr, out)
    # The shared parser requires Unicode surrogate pairs, not Python's broader
    # treatment of escaped isolated surrogates.
    p = subprocess.run([exe], input=b'"\\uD800"\n"\\uD83D\\uDE42"', capture_output=True)
    assert p.returncode == 1 and json.loads(p.stdout)["valid"] == 1 and not p.stderr
    with tempfile.TemporaryDirectory(prefix="zincar-jsonl-fd-") as d:
        with (Path(d) / "write-only").open("wb") as write_only:
            p = subprocess.run([exe], stdin=write_only, capture_output=True, timeout=20)
        assert p.returncode == 2 and p.stdout == b"" and b"input read failed" in p.stderr
    print("JSON Lines oracle, EOF/refill boundaries, UTF-8 and input errors: PASS", flush=True)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    modes = p.add_mutually_exclusive_group()
    modes.add_argument("--llvm-only", action="store_true", help="run just the extra Linux LLVM leg")
    modes.add_argument("--llvm", action="store_true", help="also run the native-host LLVM build")
    args = p.parse_args()
    with tempfile.TemporaryDirectory(prefix="zincar-jsonl-") as d:
        llvm = ["--backend=llvm", "--opt"]
        modes = [llvm] if args.llvm_only else [[], ["--opt"]] + ([llvm] if args.llvm else [])
        for flags in modes:
            exe = Path(d) / "zjsonl"
            subprocess.run([ROOT / "bin/zincar", "build", SOURCE, "--safe", *flags,
                            "--module-source", "experiments/real-project/jsonparse.zcr",
                            "--module-source", "experiments/real-project/jsonchars.zcr",
                            "-o", exe], cwd=ROOT, check=True)
            exercise(exe)


if __name__ == "__main__":
    main()
