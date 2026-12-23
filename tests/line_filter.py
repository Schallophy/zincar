"""Exercise the stock filter using native files/pipes and the real IR interpreter."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
USAGE = b"usage: line-filter [--max-line-bytes N] [--] NEEDLE [FILE|-]\n"
SPLIT = b"hit" + b"x" * (8191 - 3)
LONG_NEEDLE = "\u8bcd" + "x" * 8192
LARGE = LONG_NEEDLE.encode() + b"y" * (384 * 1024) + b"\x00\xff"
CASES = (
    ("binary split CRLF", ["hit"], SPLIT + b"\r\nignore\r\nhit\x00\xff\r",
     (0, SPLIT + b"\nhit\x00\xff\r\n", b"")),
    ("no old line or needle cap", [LONG_NEEDLE], b"\n" + LARGE,
     (0, LARGE + b"\n", b"")),
    ("earlier output survives limit", ["--max-line-bytes", "4", "hit"],
     b"none\r\nhit\r\nhit!x\nuntouched hit\n",
     (1, b"hit\n", b"line-filter: line 3: input line exceeds byte limit\n")),
    ("CRLF excluded from limit", ["--max-line-bytes", "4", ""], b"abcd\r\nabcd\n",
     (0, b"abcd\nabcd\n", b"")),
    ("zero limit permits blank lines", ["--max-line-bytes", "0", ""], b"\r\nx\n",
     (1, b"\n", b"line-filter: line 2: input line exceeds byte limit\n")),
    ("escaped literal option needle", ["--", "--max-line-bytes"], b"x\n--max-line-bytes=hi",
     (0, b"--max-line-bytes=hi\n", b"")),
    ("empty input", ["hit"], b"", (0, b"", b"")),
)
BAD_CLI = (
    [], ["--"], ["--max-line-bytes"], ["--max-line-bytes", "2"],
    ["--max-line-bytes", "", "x"], ["--max-line-bytes", "-1", "x"],
    ["--max-line-bytes", "+1", "x"], ["--max-line-bytes", "12x", "x"],
    ["--max-line-bytes", "9223372036854775808", "x"],
    ["--max-line-bytes", "18446744073709551616", "x"], ["x", "-", "extra"],
)


def check_native(exe, work, env):
    def check(args, data, expected):
        p = subprocess.run([exe, *args], cwd=work, env=env, input=data,
                           capture_output=True, timeout=30)
        got = p.returncode, p.stdout, p.stderr
        assert got == expected, (str(args)[:120], got[0], got[1][:80], len(got[1]), got[2])

    source = work / "binary input !"
    for _, options, data, expected in CASES:
        source.write_bytes(data)
        check([*options, source], b"", expected)
        check([*options, "-"], data, expected)
    check(["hit"], b"hit", (0, b"hit\n", b""))
    check(["--max-line-bytes", "9223372036854775807", "hit"], b"hit", (0, b"hit\n", b""))
    for args in BAD_CLI:
        check(args, b"", (2, b"", USAGE))
    missing = "not-a-directory/missing"
    check(["hit", missing], b"", (1, b"", b"line-filter: cannot open " + missing.encode() + b"\n"))


IR_DRIVER = r'''
import importlib
import runpy
import sys
from pathlib import Path
sys.path.insert(0, sys.argv[1])
Interp = importlib.import_module("ir.interp").Interp
parse = importlib.import_module("ir.model").parse
fixture = runpy.run_path(str(Path(sys.argv[1]) / "tests/line_filter.py"))
CASES = fixture["CASES"]
full = sys.argv[2] == "full"
module = parse(sys.stdin.read())

def check(options, data, expected, *, named=False, read_failure=False, alloc_failure=False):
    m = Interp(module)
    argv = (m.data_end + 7) & ~7
    args = ["line-filter", *options, "filter-input" if named else "-"]
    cursor = argv + 8 * (len(args) + 1)
    for i, arg in enumerate(args):
        encoded = arg.encode("utf-8") + b"\0"
        m.mem.store(argv, i * 8, cursor)
        m.mem.write(cursor, encoded)
        cursor += len(encoded)
    assert cursor < m.mem_floor
    snapshot = m.globals[".g2147483647"]
    m.mem.store(snapshot, 0, len(args))
    m.mem.store(snapshot, 8, argv)
    offset = 0
    opens, closes = [], []
    seen = {1: [], 2: []}
    old_alloc = m.syscalls["mem_alloc"]
    interrupted = False

    def open_file(p, flags):
        assert named and m.mem.cstr(p) == "filter-input" and flags == 0
        opens.append(41)
        return 41

    def read(fd, pointer, count):
        nonlocal offset, interrupted
        assert fd == (41 if named else 0)
        if not interrupted:
            interrupted = True
            return -4
        if offset == len(data) and read_failure:
            return -5
        # Cap below scratch size to require refill and exercise binary data.
        got = data[offset:offset + min(count, 4093)]
        if got:
            m.mem.write(pointer, got)
        offset += len(got)
        return len(got)

    def write(fd, pointer, count):
        seen[fd].append(m.mem.read(pointer, count))
        return count

    def close(fd):
        closes.append(fd)
        return 0

    def allocate(size):
        return -12 if alloc_failure and size >= 128 else old_alloc(size)

    m.syscalls.update(open=open_file, read=read, write=write, close=close, mem_alloc=allocate)
    got = m.call("main", []), b"".join(seen[1]), b"".join(seen[2])
    assert got == expected, (options[:1], got[0], len(got[1]), got[2])
    assert not m.mappings
    assert opens == closes == ([41] if named else []), (opens, closes)

for ix, named in ((0, False), (1, True), (2, True), (4, False)):
    _, options, src, expected = CASES[ix]
    if ix == 1 and not full:
        # Keep both daily IR modes past the old needle cap and across several
        # refills. Native daily and the explicit IR stress use the full line.
        matching = options[0].encode() + b"y" * 8192 + b"\x00\xff"
        src, expected = b"\n" + matching, (0, matching + b"\n", b"")
    check(options, src, expected, named=named)

check(["--max-line-bytes", "9223372036854775808", "hit"], b"", (2, b"", fixture["USAGE"]))
check(["hit"], b"hit good\r\nhit unfinished",
      (1, b"hit good\n", b"line-filter: line 2: input read failed\n"),
      named=True, read_failure=True)
check(["hit"], b"hit good\r\nhit" + b"x" * 600,
      (1, b"hit good\n", b"line-filter: line 2: cannot allocate input line\n"),
      alloc_failure=True)
'''


def exercise(compiler, root, target, source_fixture, *, env=None, full=False):
    host = [sys.executable, "-I", "-B", "-c", IR_DRIVER, str(ROOT), "full" if full else "daily"]
    def check_mode(flags):
        ir = subprocess.check_output([compiler, source_fixture.as_posix(), "--emit=ir", "--safe",
                                      "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix(),
                                      "--source-cwd=" + str(root.resolve()),
                                      "--module-source=lib/decimal.zcr",
                                      "--module-source=lib/line_reader.zcr",
                                      *flags], cwd=root, env=env, timeout=90)
        subprocess.run(host, input=ir, cwd=root, env=env, timeout=90, check=True)
    # Each mode compiles the same immutable source and runs its own
    # interpreter and injected I/O state; wait for both real results.
    with ThreadPoolExecutor(max_workers=2) as pool:
        for future in (pool.submit(check_mode, []), pool.submit(check_mode, ["--opt"])):
            future.result()
    print(f"Growing line filter: real IR plain/opt ({'full stress' if full else 'daily'}), "
          "byte-exact limits and read/allocation failures PASS", flush=True)
