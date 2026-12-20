"""Byte-exact JSON Lines smoke and opt-in end-to-end throughput."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import statistics
import os
import subprocess
import tempfile
import time


def check(binary, data, expected, *, status=0, error=b""):
    p = subprocess.run([binary], input=data, capture_output=True, timeout=30)
    assert (p.returncode, p.stdout) == (status, expected), (p.returncode, p.stdout[:160], p.stderr)
    assert (error in p.stderr if error else not p.stderr), p.stderr


def exercise_file_and_limits(binary):
    with tempfile.TemporaryDirectory(prefix="jsonl file ") as tmp:
        cwd = Path(tmp)
        source = cwd / "-input \u96ea.jsonl"

        def run(args, data, expected, status=0, error=b"", file=False):
            cmd = [binary, *args]
            if file:
                source.write_bytes(data)
                cmd += ["--", source.name]
            p = subprocess.run(cmd, cwd=cwd, input=b"not stdin" if file else data,
                               capture_output=True, timeout=30)
            assert (p.returncode, p.stdout) == (status, expected), (cmd, p.returncode, p.stdout[:160], p.stderr)
            assert (error in p.stderr if error else not p.stderr), (cmd, p.stderr)
            if file:
                assert source.read_bytes() == data
                source.rename(cwd / "renamed")
                (cwd / "renamed").unlink()

        out = b'{"active":true}\n'
        large = b'{"name":"' + "\u96ea😀".encode() * 48000 + b'"}'
        for file in (False, True):
            run([], b"{}\r\n" + large, out + large[:-1] + b',"active":true}\n', file=file)
            run([], b"{}\n" + large + b"oops\n{}\n", out, 1, b"line 2, byte column ", file)
            run(["--max-line-bytes", str(len(large))], large + b"\r\n",
                large[:-1] + b',"active":true}\n', file=file)
            run(["--max-line-bytes", str(len(large) - 1)], b"{}\n" + large + b"\n{}\n",
                out, 1, b"line 2: input record exceeds byte limit", file)
            entry = b" " * 8189 + b"{}"
            run(["--max-line-bytes", "8191"], entry + b"\r\n", entry[:-1] + b'"active":true}\n', file=file)
            run(["--max-line-bytes", "8191"], entry + b"\r", b"", 1,
                b"line 1: input record exceeds byte limit", file)
            run(["--max-line-bytes", "0"], b"", b"", file=file)
            run(["--max-line-bytes", "0"], b"\r\n", b"", 1, b"line 1, byte column ", file)
        run(["-"], b"{}", out)
        source.write_bytes(b"{}")
        run(["./" + source.name], b"not stdin", out)
        run(["missing"], b"{}", b"", 1, b"cannot open missing")
        for options in (["--max-line-bytes"], ["--max-line-bytes", ""],
                        ["--max-line-bytes", "-1"], ["--max-line-bytes", "1x"],
                        ["--max-line-bytes", "9223372036854775808"], ["--unknown"],
                        ["-x"], ["input", "extra"]):
            run(options, b"{}", b"", 2, b"usage: jsonl-active")


def exercise_decimal_limit(binary):
    usage = b"usage: jsonl-active [--max-line-bytes N] [--] [FILE|-]\n"
    updated = b'{"active":true}\n'
    for option, expected in (
        ("2", (0, updated, b"")),
        ("0002", (0, updated, b"")),
        ("0" * 80 + "2", (0, updated, b"")),
        ("9223372036854775807", (0, updated, b"")),
        ("09223372036854775807", (0, updated, b"")),
        ("", (2, b"", usage)),
        ("+2", (2, b"", usage)),
        ("-0", (2, b"", usage)),
        (" 2", (2, b"", usage)),
        ("2 ", (2, b"", usage)),
        ("２", (2, b"", usage)),
        ("9223372036854775808", (2, b"", usage)),
        ("18446744073709551615", (2, b"", usage)),
        ("18446744073709551616", (2, b"", usage)),
        ("9" * 80 + "x", (2, b"", usage)),
    ):
        p = subprocess.run([binary, "--max-line-bytes", option], input=b"{}",
                           capture_output=True, timeout=30)
        assert (p.returncode, p.stdout, p.stderr) == expected, (option, p)


def exercise(binary, *, fixed=False):
    check(binary, b'{}\r\n{"p":1e+090,"k":[true,{"active":null}]}',
          b'{"active":true}\n{"p":1e+090,"k":[true,{"active":null}],"active":true}\n')
    check(binary, b' {"act\\u0069ve": [0,2], "q":-0, "q":0.00} \r\n',
          b' {"act\\u0069ve": true, "q":-0, "q":0.00} \n')
    check(binary, b'{}\n{}\r\n{"key":}\r\n{"sentinel":99}\n', b'{"active":true}\n{"active":true}\n',
          status=1, error=b"line 3, byte column 8:")
    for blank in (b'\r\n', b' \t\r\n'):
        check(binary, b'{}\r\n' + blank + b'{"sentinel":99}\n', b'{"active":true}\n',
              status=1, error=b"line 2, byte column ")
    check(binary, b'{"active":false,"act\\u0069ve":null}\n{}\n', b"",
          status=1, error=b"duplicate active key")
    check(binary, b'[]\n', b"", status=1, error=b"expected a JSON object")
    check(binary, b'{"x":"\xff"}\n', b"", status=1, error=b"line 1, byte column 7:")
    check(binary, b'{"active":false} trailing\n', b"", status=1, error=b"line 1, byte column 18:")
    # A complete record must be emitted while the pipe is still open,
    # including a line whose CRLF is split exactly at scratch refill.
    with subprocess.Popen([binary], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child:
        with ThreadPoolExecutor(max_workers=1) as pool:
            try:
                blocks = 1 if fixed else 13
                entry = b" " * (blocks * 8192 - 3) + b"{}"
                expected = entry[:-1] + b'"active":true}\n'
                child.stdin.write(entry + b"\r")
                child.stdin.flush()
                child.stdin.write(b"\n")
                child.stdin.flush()
                read = pool.submit(child.stdout.read, len(expected))
                assert read.result(timeout=15) == expected, "no record before pipe EOF"
                extra, error = child.communicate(input=b"{}\n", timeout=15)
                assert (child.returncode, extra, error) == (0, b'{"active":true}\n', b""), child.returncode
            finally:
                if child.poll() is None:
                    child.kill()
    # Wrong access modes force real read/write failures without signal or
    # platform-specific special devices. Win32 standard handle inheritability
    # and error translation are checked by its own source-installed CI.
    if os.name == "posix":
        with os.fdopen(os.open(os.devnull, os.O_WRONLY), "wb") as sink:
            failed_read = subprocess.run([binary], stdin=sink, capture_output=True, timeout=10)
        assert (failed_read.returncode, failed_read.stdout) == (1, b""), failed_read
        assert b"line 1: input read failed" in failed_read.stderr, failed_read
        with open(os.devnull, "rb") as read_only:
            failed_write = subprocess.run([binary], input=b"{}\n", stdout=read_only,
                                          stderr=subprocess.PIPE, timeout=10)
        assert failed_write.returncode == 1, failed_write
        assert b"line 1: stdout write failed" in failed_write.stderr, failed_write
    if not fixed:
        payload = "\u96ea😀".encode() * 100000
        check(binary, b'{"nested":{"x":"' + payload + b'"},"tail":-0}\r\n{}\n',
              b'{"nested":{"x":"' + payload + b'"},"tail":-0,"active":true}\n{"active":true}\n')
        check(binary, b'{}\n{"x":"' + payload + b'"oops}\n', b'{"active":true}\n',
              status=1, error=b"line 2, byte column ")
    if not fixed:
        exercise_file_and_limits(binary)
    print("JSONL active PASS: exact bytes, duplicates, syntax and physical lines"
          + ("" if fixed else ", file/stdin growth, payload ceiling and invalid records"), flush=True)


def benchmark(binary, reference, mib, runs, fixed):
    with tempfile.TemporaryDirectory() as tmp:
        source, wanted, target = [Path(tmp) / n for n in ("input", "expected", "out")]
        shapes = (
            (b'{"name":"r","n":-0.000e2}\n', b'{"name":"r","n":-0.000e2,"active":true}\n'),
            (b'{"active":false,"x":"' + b'a' * (96 * 1024) + b'"}\n',
             b'{"active":true,"x":"' + b'a' * (96 * 1024) + b'"}\n'),
        )
        for pair in shapes:
            n = max(1, mib * 1024 * 1024 // len(pair[0]))
            source.write_bytes(pair[0] * n)
            wanted.write_bytes(pair[1] * n)
            expected = wanted.read_bytes()
            modes = [(binary, "fixed" if fixed else "growing")] if reference is None else [(reference, "fixed"), (binary, "growing")]
            results = {label: [] for _, label in modes}
            for cycle in range(runs):
                for exe, label in (modes if cycle % 2 == 0 else reversed(modes)):
                    with source.open("rb") as fin, target.open("wb") as fout:
                        start = time.perf_counter_ns()
                        subprocess.run([exe], stdin=fin, stdout=fout, check=True, timeout=60)
                        results[label].append((time.perf_counter_ns() - start) / 1e6)
                    assert target.read_bytes() == expected, label
            print(json.dumps({"records": n, "input_bytes": source.stat().st_size,
                              "output_bytes": len(expected),
                              "ms": {k: {"median": statistics.median(v), "range": [min(v), max(v)]}
                                     for k, v in results.items()}}))


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("binary", type=Path)
    parser.add_argument("--fixed", action="store_true")
    parser.add_argument("--bench", action="store_true")
    parser.add_argument("--reference", type=Path)
    parser.add_argument("--mib", type=int, default=24)
    parser.add_argument("--runs", type=int, default=9)
    args = parser.parse_args()
    binary = args.binary.resolve()
    exercise(binary, fixed=args.fixed)
    if not args.fixed:
        exercise_decimal_limit(binary)
    if args.bench:
        benchmark(binary, args.reference and args.reference.resolve(), args.mib, args.runs, args.fixed)
