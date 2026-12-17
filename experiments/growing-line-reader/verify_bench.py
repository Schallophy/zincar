"""Byte-exact fixed reference acceptance and paired reader-only CLI benchmarks."""
from argparse import ArgumentParser
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from statistics import median
import sys
import subprocess
import tempfile
from time import perf_counter_ns

ROOT = Path(__file__).resolve().parents[2]
PROBE = Path(__file__).with_name("fixed-probe.zcr")
FIXED_CAP = 262144


def records(data):
    """Oracle: physical LF records; only CR followed immediately by LF is an ending."""
    offset = 0
    while offset < len(data):
        at = data.find(b"\n", offset)
        if at < 0:
            yield data[offset:], 0
            return
        body = data[offset:at]
        if body.endswith(b"\r"):
            yield body[:-1], 2
        else:
            yield body, 1
        offset = at + 1


def pair(a, b):
    return f"{a:016x}{b:016x}".encode("ascii")


def frame(body, ending):
    return pair(ending, len(body)) + body


def digest(data):
    value = 0
    count = 0
    for body, ending in records(data):
        n = len(body)
        first, last = (body[0], body[-1]) if body else (0, 0)
        value = (value * 31 + n * 3 + ending * 7 + first * 11 + last * 13) & 2147483647
        count += 1
    return pair(count, value)


def result(binary, mode, data):
    p = subprocess.run([binary, mode], cwd=ROOT, input=data, capture_output=True, timeout=20)
    return p.returncode, p.stdout, p.stderr


def expect(name, actual, expected):
    if actual != expected:
        raise AssertionError(f"{name}: {repr(actual)[:240]} != {repr(expected)[:240]}")


def pipe_handshake(binary):
    argv = [binary, "--frames"]
    with subprocess.Popen(argv, cwd=ROOT, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE) as child:
        with ThreadPoolExecutor(max_workers=1) as reader:
            try:
                # Keep the pipe open with an incomplete CRLF payload. The child
                # must publish the first LF before we send the next chunk.
                child.stdin.write(b"a\n\r")
                child.stdin.flush()
                prefix = frame(b"a", 1)
                got = reader.submit(child.stdout.read, len(prefix)).result(timeout=10)
                expect("emit while pipe open", got, prefix)
                rest, err = child.communicate(input=b"\nbare\r", timeout=10)
                expect("pipe split CRLF and EOF", (child.returncode, rest, err),
                       (0, frame(b"", 2) + frame(b"bare\r", 0), b""))
            finally:
                if child.poll() is None:
                    child.kill()


def verify_fixed(binary):
    cases = (
        b"", b"\n\n", b"\r\n", b"bare\r", b"ab\r\r\n\x00\xffx\n",
        b"x" * 8191 + b"\r\n\n", b"q" * 98304 + b"\r\nlast",
        b"x" * FIXED_CAP + b"\r\nlast",
    )
    for data in cases:
        expected_frames = b"".join(frame(body, ending) for body, ending in records(data))
        expect(f"frames ({len(data)} input bytes)", result(binary, "--frames", data),
               (0, expected_frames, b""))
        expect(f"digest ({len(data)} input bytes)", result(binary, "--digest", data),
               (0, digest(data), b""))
    oversize = b"ok\n" + b"x" * (FIXED_CAP + 1) + b"\nnext\n"
    expect("over-cap status, no partial line", result(binary, "--frames", oversize),
           (2, frame(b"ok", 1), b"record exceeds capacity\n"))
    pipe_handshake(binary)
    print("FIXED REFERENCE PASS: binary frames, byte limits and live short-read pipe", flush=True)


def verify_candidate(binary):
    # The candidate probe is expected to expose the same digest/frame protocol,
    # but wire a default growable buffer and no fixed-capacity output ceiling.
    for data in (b"", b"a\r\n\n\x00\xff\r", b"q" * (FIXED_CAP + 48) + b"\r\nnext\n",
                 b"x" * (2 * FIXED_CAP + 7) + b"\nlater\r"):
        want = b"".join(frame(body, ending) for body, ending in records(data))
        expect("growing exact frames", result(binary, "--frames", data), (0, want, b""))
        expect("growing digest", result(binary, "--digest", data), (0, digest(data), b""))
    pipe_handshake(binary)
    # Candidate fixtures deliberately compile explicit owner caps. Their
    # limit error must never look like a shortened successful output frame.
    exact = b"x" * 8192
    limit_input = exact + b"\r\n" + b"z" * 8193 + b"\nnext\n"
    expect("configured cap and sticky stop", result(binary, "--frames-limit", limit_input),
           (2, frame(exact, 2), b"record exceeds capacity\n"))
    expect("zero cap accepts blank records", result(binary, "--frames-zero", b"\r\n\n"),
           (0, frame(b"", 2) + frame(b"", 1), b""))
    expect("zero cap rejects unterminated bare CR", result(binary, "--frames-zero", b"\r"),
           (2, b"", b"record exceeds capacity\n"))
    print("GROWING PROBE PASS: common framing, pipe, growth and explicit ceilings", flush=True)


def write_workload(file, pattern, target_bytes):
    copies = max(1, target_bytes // len(pattern))
    block = pattern * max(1, min(copies, 1048576 // len(pattern)))
    with file.open("wb") as out:
        while copies:
            times = min(copies, len(block) // len(pattern))
            out.write(block[: times * len(pattern)])
            copies -= times


def sample(binary, file, mode):
    with file.open("rb") as stream:
        start = perf_counter_ns()
        p = subprocess.run([binary, mode], cwd=ROOT, stdin=stream,
                           capture_output=True, timeout=60)
        wall = perf_counter_ns() - start
    if (p.returncode, p.stderr) != (0, b""):
        raise AssertionError((binary, mode, p.returncode, p.stderr))
    if len(p.stdout) != 96:
        raise AssertionError((binary, mode, p.stdout))
    elapsed, first_longest, setup, maximum = (
        int(p.stdout[i:i + 16], 16) for i in (32, 48, 64, 80))
    return wall, elapsed, first_longest, setup, maximum, p.stdout[:32]


def benchmark(work, baseline, candidate, mib, repeats, stock=None):
    short = b"f" * 63 + b"\n"
    mixed = (b"k" * 31 + b"\n\n" + b"x" * 8191 + b"\r\n"
             + b"z" * 98304 + b"\n")
    for key, title, maximum, pattern in (
            ("short", "64-byte LF records", 63, short),
            ("mixed", "mixed, up to 96 KiB", 98304, mixed)):
        data = work / "workload"
        write_workload(data, pattern, mib * 1024 * 1024)
        expected = digest(data.read_bytes())
        nlines = int(expected[:16], 16)
        columns = [("fixed", baseline, "--bench-" + key)]
        if stock is not None:
            columns.insert(0, ("original-fixed", stock, "--bench-" + key))
        if candidate is not None:
            columns.extend((("growing/pre-reserved", candidate, "--bench-" + key),
                            ("growing/empty", candidate, "--cold-" + key)))
        for _, binary, mode in columns:
            expect("benchmark warmup digest", sample(binary, data, mode)[-1], expected)
        times = {name: [] for name, _, _ in columns}
        for i in range(repeats):
            for name, binary, mode in columns if i % 2 == 0 else reversed(columns):
                wall, elapsed, first, setup, n, report = sample(binary, data, mode)
                expect("benchmark digest", (report, n), (expected, maximum))
                times[name].append((wall, elapsed, first, setup))
        size = data.stat().st_size / (1024 * 1024)
        print(f"{title} ({size:.1f} MiB, {nlines} records, {repeats} timed runs):", flush=True)
        for name, values in times.items():
            rows = list(zip(*values))
            loop = [x / nlines for x in rows[1]]
            print(f"  {name}: loop {median(loop):.1f} ns/line "
                  f"[{min(loop):.1f}, {max(loop):.1f}], "
                  f"wall {median(rows[0]) / 1e6:.2f} ms, "
                  f"first max {median(rows[2]) / 1000:.1f} us, "
                  f"reserve + touch {median(rows[3]) / 1000:.1f} us", flush=True)
        def paired(left, reference):
            ratios = [(a[1] / b[1] - 1) * 100 for a, b in zip(times[left], times[reference])]
            print(f"  paired {left} vs {reference}: median {median(ratios):+.1f}% "
                  f"[{min(ratios):+.1f}%, {max(ratios):+.1f}%]", flush=True)

        if stock is not None:
            paired("fixed", "original-fixed")
        if candidate is not None:
            paired("growing/pre-reserved", "fixed")
            if stock is not None:
                paired("growing/pre-reserved", "original-fixed")


def main():
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("--stock", type=Path, help="original fixed scanner, built with the same timed probe")
    parser.add_argument("--candidate", type=Path, help="future growing-reader probe executable")
    parser.add_argument("--mib", type=int, default=16)
    parser.add_argument("--repeats", type=int, default=5)
    parser.add_argument("--verify-only", action="store_true")
    args = parser.parse_args()
    if args.mib < 1 or args.repeats < 1:
        parser.error("MiB and repeat count must be positive")
    with tempfile.TemporaryDirectory(prefix="zincar-line-growth-baseline-") as temp:
        work = Path(temp)
        fixed = work / "fixed-probe"
        subprocess.run([ROOT / "bin/zincar", "build", PROBE, "--safe", "--opt", "-o", fixed],
                       cwd=ROOT, check=True)
        candidate = args.candidate.resolve() if args.candidate else None
        stock = args.stock.resolve() if args.stock else None
        verify_fixed(fixed)
        if candidate is not None:
            verify_candidate(candidate)
        if not args.verify_only:
            benchmark(work, fixed, candidate, args.mib, args.repeats, stock)


if __name__ == "__main__":
    main()
