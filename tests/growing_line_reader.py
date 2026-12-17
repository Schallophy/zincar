"""Observe real growing-line IR against deterministic read and allocation hooks."""
from pathlib import Path
import json
import platform
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
GROW_PROBE = ROOT / "experiments/growing-line-reader/growing-probe.zcr"
FAULT_PROBE = ROOT / "tests/fixtures/growing-line-fault.zcr"

# Separate test host: no runtime failure-test switches or private library API.
DRIVER = r"""
import importlib
import json
import sys

sys.path.insert(0, sys.argv[1])
Interp = importlib.import_module("ir.interp").Interp
parse = importlib.import_module("ir.model").parse
mode = sys.argv[2]
ir = sys.stdin.read()

def benchmark(maximum, warm):
    interp = Interp(parse(ir))
    payload = b"x" * maximum
    data = payload + b"\r\nshort\n" + payload + b"\n"
    offset = 0
    phase = 0
    allocations = []
    writes = []
    real_alloc = interp.syscalls["mem_alloc"]

    def tick():
        nonlocal phase
        phase += 1
        return phase * 1000

    def alloc(size):
        result = real_alloc(size)
        allocations.append((phase, size))
        assert result > 0, size
        return result

    def read(fd, addr, size):
        nonlocal offset
        assert fd == 0
        chunk = data[offset:offset + min(size, 4093)]
        interp.mem.write(addr, chunk)
        offset += len(chunk)
        return len(chunk)

    def write(fd, addr, size):
        assert fd == 1
        writes.append(interp.mem.read(addr, size))
        return size

    interp.syscalls.update(mem_alloc=alloc, monotonic_ns=tick, read=read, write=write)
    assert interp.call("run_bench", [maximum, warm]) == 0
    assert not interp.mappings and offset == len(data)
    fields = b"".join(writes)
    assert len(fields) == 96 and int(fields[:16], 16) == 3 and int(fields[-16:], 16) == maximum
    assert allocations, (phase, maximum, warm)
    if warm:
        # First two clocks bracket only reserve, third begins reader timing.
        assert phase == 5 and allocations == [(1, maximum)], allocations
    else:
        # First clock begins timed reading; second observes the first max line,
        # third ends the loop. All growth belongs to that initial long line.
        assert phase == 3 and all(moment == 1 for moment, _ in allocations), allocations
    return allocations

def failure(code):
    interp = Interp(parse(ir))
    # EINTR before split CRLF and another EINTR between CR and LF. Fail after
    # successfully appending the next line's first full scratch fragment.
    events = [-4, b"ok\r", -4, b"\n", b"abcd",
              b"efgh" if code == -12 else -5, b"NEV!"]
    allocation_sizes = []
    real_alloc = interp.syscalls["mem_alloc"]

    def read(fd, addr, size):
        item = events.pop(0)
        if isinstance(item, int):
            return item
        assert len(item) <= size
        interp.mem.write(addr, item)
        return len(item)

    def alloc(size):
        allocation_sizes.append(size)
        return -12 if code == -12 and size == 8 else real_alloc(size)

    interp.syscalls.update(mem_alloc=alloc, read=read)
    assert interp.call("check_failure", [code]) == 42
    assert events == [b"NEV!"], events
    assert not interp.mappings
    assert allocation_sizes == ([1, 2, 4, 8] if code == -12 else [1, 2, 4]), allocation_sizes

if mode == "benchmark":
    print(json.dumps({maximum: {"warm": benchmark(maximum, 1), "empty": benchmark(maximum, 0)}
                      for maximum in (63, 98304)}))
else:
    failure(-12)
    failure(-5)
    print("growing IR PASS: EINTR, split CRLF, sticky allocation/I/O errors, no drain")
"""


def native_target():
    if sys.platform == "darwin":
        return "macos-aarch64" if platform.machine() == "arm64" else "macos-x86_64"
    return "windows-x86_64" if sys.platform == "win32" else "linux-x86_64"


def exercise(compiler, root, target, *, env=None):
    for label, source in (("benchmark", GROW_PROBE), ("fault", FAULT_PROBE)):
        src = root / source.relative_to(ROOT)
        # The raw loader finds relative imports using forward slashes. The
        # installed CLI normalizes paths, but this direct IR invocation does not.
        command = [compiler, src.as_posix(), "--safe", "--emit=ir", "--target=" + target,
                   "--stdlib-root=" + (root / "lib").as_posix()]
        p = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=90)
        if p.returncode or p.stderr:
            raise AssertionError((command, p.returncode, p.stderr))
        instrumented = subprocess.run(
            [sys.executable, "-I", "-B", "-c", DRIVER, str(ROOT), label],
            cwd=root, env=env, input=p.stdout, capture_output=True, timeout=120)
        if instrumented.returncode or instrumented.stderr:
            raise AssertionError((label, instrumented.returncode, instrumented.stderr))
        if label == "benchmark":
            runs = json.loads(instrumented.stdout)
            print(f"growing IR PASS: warm reserve/loop and cold growth timings: {runs}", flush=True)
        else:
            print(instrumented.stdout.decode("ascii").strip(), flush=True)


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: tests/growing_line_reader.py PATH/TO/zincar1")
    exercise(Path(sys.argv[1]).resolve(), ROOT, native_target())
