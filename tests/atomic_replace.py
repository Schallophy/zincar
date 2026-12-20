"""Check exact native file publication and instrumented IR failure ordering."""
from pathlib import Path
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path("tests/fixtures/atomic-replace.zcr")


def native(exe, work, *, windows=False, env=None):
    parent = work / "atomic \u96ea"
    parent.mkdir()
    dest = parent / "data"
    old = b"old bytes"
    dest.write_bytes(old)
    data = bytes((0, 1, 2, 255, 10))

    def run(path, mode, expected):
        got = subprocess.run([exe, path, mode], cwd=parent, env=env, capture_output=True, timeout=30)
        assert (got.returncode, got.stdout, got.stderr) == (expected, b"", b""), got

    if windows:
        run(dest, "--small", 77)
        assert dest.read_bytes() == old and set(parent.iterdir()) == {dest}
        print("Atomic replace: Windows native reports unsupported, no file changes", flush=True)
        return

    with dest.open("rb") as hold:
        run(dest.name, "--small", 0)
        assert hold.read() == old  # previously opened fd still reads the old inode
    assert dest.read_bytes() == data
    assert (dest.stat().st_mode & 0o777) & ~0o600 == 0
    run(dest, "--invalid", 32)
    assert dest.read_bytes() == data
    run(dest, "--empty", 0)
    assert dest.read_bytes() == b""
    run(dest, "--small", 0)

    # A rename failure must remove only this attempt’s staging file.
    directory = parent / "block"
    directory.mkdir()
    kept = directory / "kept"
    kept.write_bytes(b"sentinel")
    run(directory, "--small", 111)
    assert kept.read_bytes() == b"sentinel"
    assert set(parent.iterdir()) == {dest, directory}

    referent = parent / "unrelated"
    referent.write_bytes(b"do not truncate me")
    link = parent / "link"
    link.symlink_to(referent.name)
    run(link, "--small", 0)
    assert not link.is_symlink() and link.read_bytes() == data
    assert referent.read_bytes() == b"do not truncate me"

    # Hold starting writers until the parent reserves exact candidate names.
    # This proves the native kernel flags, not merely failure propagation.
    for count in (1, 32):
        with subprocess.Popen([exe, dest, "--wait"], cwd=parent, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            candidates = [parent / f".{child.pid:010d}.{i:02d}" for i in range(count)]
            for candidate in candidates:
                candidate.symlink_to(referent.name)
            stdout, stderr = child.communicate(input=b"x", timeout=30)
            assert (child.returncode, stdout, stderr) == (0 if count == 1 else 2, b"", b"")
            assert all(candidate.is_symlink() for candidate in candidates)
            assert referent.read_bytes() == b"do not truncate me"
            for candidate in candidates:
                candidate.unlink()
    assert set(parent.iterdir()) == {dest, directory, referent, link}

    # Racing writers publish whole file versions only; no staging files remain.
    size = 1048576
    versions = {byte * size for byte in (b"A", b"B", b"C", b"D", b"E", b"F")}
    dest.write_bytes(b"old")
    writers = [subprocess.Popen([exe, dest, marker], cwd=parent, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE)
               for marker in "ABCDEF"]
    try:
        deadline = time.monotonic() + 30
        while any(child.poll() is None for child in writers):
            assert time.monotonic() < deadline, "concurrent writers did not finish"
            assert dest.read_bytes() in versions | {b"old"}
        for child in writers:
            stdout, stderr = child.communicate(timeout=30)
            assert (child.returncode, stdout, stderr) == (0, b"", b"")
    finally:
        for child in writers:
            if child.poll() is None:
                child.kill()
                child.wait()
    assert dest.read_bytes() in versions
    assert set(parent.iterdir()) == {dest, directory, referent, link}
    print("Atomic replace: native binary/empty, permissions, failed publication, symlink, concurrent versions PASS",
          flush=True)


MODELED = r"""
import importlib
import sys
sys.path.insert(0, sys.argv[1])
Interp = importlib.import_module("ir.interp").Interp
parse = importlib.import_module("ir.model").parse
module = parse(sys.stdin.read())

def with_args(dest):
    m = Interp(module)
    args = ["atomic-replace", dest, "--small"]
    base = (m.data_end + 7) & ~7
    cursor = base + 8 * (len(args) + 1)
    for i, arg in enumerate(args):
        raw = arg.encode() + bytes([0])
        m.mem.store(base, i * 8, cursor)
        m.mem.write(cursor, raw)
        cursor += len(raw)
    assert cursor < m.mem_floor
    snap = m.globals[".g2147483647"]
    m.mem.store(snap, 0, len(args))
    m.mem.store(snap, 8, base)
    return m

def run(result, expected, *, dest="target", creates=(41,), writes=(), close=0, rename=0, cleanup=0):
    m = with_args(dest)
    pid, call = 1234, []
    open_results, write_results = iter(creates), iter(writes)
    original, staged, live = bytes([42]), bytearray(), None

    def create(path, mode):
        nonlocal live
        name = m.mem.cstr(path)
        code = next(open_results)
        call.append(("create", name))
        assert mode == 384 and name != dest
        if code >= 0:
            assert live is None
            live = name
        return code

    def write(fd, p, n):
        assert fd == 41 and live is not None
        payload = m.mem.read(p, n)
        call.append(("write", payload))
        count = next(write_results)
        if count > 0:
            staged.extend(payload[:count])
        return count

    def closed(fd):
        assert fd == 41 and live is not None
        call.append("close")
        return close

    def moved(src, dst):
        nonlocal original, live
        assert m.mem.cstr(src) == live and m.mem.cstr(dst) == dest
        call.append("rename")
        if rename == 0:
            original = bytes(staged)
            live = None
        return rename

    def unlink(path):
        nonlocal live
        assert m.mem.cstr(path) == live
        call.append("unlink")
        if cleanup == 0:
            live = None
        return cleanup

    m.syscalls.update(create_exclusive=create, write=write, close=closed,
                      getpid=lambda: pid, rename=moved, unlink=unlink)
    raw = bytes((0, 1, 2, 255, 10))
    assert m.call("main", []) == result, call
    assert call == expected, call
    assert original == (raw if result == 0 else b"*"), (original, call)
    assert (live is not None) == (cleanup < 0), (live, call)
    assert not m.mappings

c0 = ("create", ".0000001234.00")
c1 = ("create", ".0000001234.01")
data = ("write", bytes((0, 1, 2, 255, 10)))
tail = ("write", bytes((2, 255, 10)))
run(0, [c0, c1, data, data, tail, "close", "rename"], creates=(-17, 41), writes=(-4, 2, 3))
run(0, [c1, data, "close", "rename"], dest=c0[1], writes=(5,))  # never stage on destination
run(58, [c0, data, tail, "close", "unlink"], writes=(2, -28), close=-4)
run(35, [c0, data, "close", "unlink"], writes=(0,))
run(64, [c0, data, "close", "unlink"], writes=(5,), close=-4)
run(111, [c0, data, "close", "rename", "unlink"], writes=(5,), rename=-21)
run(213, [c0, data, "close", "rename", "unlink"], writes=(5,), rename=-21, cleanup=-13)
run(133, [c0, data, "close", "unlink"], writes=(-5,), cleanup=-13)
run(2, [("create", ".0000001234.%02d" % i) for i in range(32)], creates=(-17,) * 32)
run(77, [c0], creates=(-38,))
run(22, [c0], creates=(-2,))
run(32, [], dest="a/")

# Exercise the interpreter's actual POSIX exclusive-create/rename/unlink
# implementations as well as the synthetic schedules above.
import os
from pathlib import Path
from tempfile import TemporaryDirectory
if os.name != "nt":
    with TemporaryDirectory(prefix="atomic-ir-") as d:
        parent = Path(d)
        dest = parent / "test"
        dest.write_bytes(b"old")
        failed = with_args(str(dest))
        actual_write = failed.syscalls["write"]
        def interrupted(fd, p, n):
            if n == 5:
                return actual_write(fd, p, 2)
            return -28
        failed.syscalls["write"] = interrupted
        assert failed.call("main", []) == 58
        assert dest.read_bytes() == b"old" and set(parent.iterdir()) == {dest}
        good = with_args(str(dest))
        assert good.call("main", []) == 0
        assert dest.read_bytes() == bytes((0, 1, 2, 255, 10))
        assert set(parent.iterdir()) == {dest}

print("Atomic replace: IR EINTR/short/zero writes, collision, close/rename/cleanup errors PASS")
"""


def exercise(compiler, root, target, work, build, *, env=None):
    exe = build("atomic-replace", FIXTURE, "--opt")
    native(exe, work, windows=target.startswith("windows"), env=env)
    command = [compiler, FIXTURE.as_posix(), "--safe", "--emit=ir", "--target=" + target,
               "--stdlib-root=" + (root / "lib").as_posix()]
    for flags in ((), ("--opt",)):
        ir = subprocess.check_output([*command, *flags], cwd=root, env=env, text=True, timeout=90)
        subprocess.run([sys.executable, "-I", "-B", "-c", MODELED, str(ROOT)],
                       input=ir, cwd=root, env=env, text=True, check=True, timeout=20)
