"""Writable owner: real native/IR files plus deterministic IR syscall failures."""
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = Path("tests/fixtures/owned-file-write.zcr")
EXPECTED = b"A\x00\xff\r\nBC"
MODEL_SOURCE = r'''
import "std:result";
import "std:io";
fn mark() i64 { return io::write_text(io::STDOUT, "D"); }
fn probe() result::Result<i64,i64> {
    let explicit = file_open_truncate("one", 384);
    var data: [4]u8 = [];
    data[0] = 65; data[1] = 66; data[2] = 67; data[3] = 68;
    if (file_write(explicit, data) != 2) { return result::Result<i64,i64>.Err(1); }
    if (file_write_all(explicit, data) != 4) { return result::Result<i64,i64>.Err(2); }
    if (file_write_all(explicit, data) != -5) { return result::Result<i64,i64>.Err(3); }
    if (file_write_all(explicit, data) != -28) { return result::Result<i64,i64>.Err(4); }
    let err = file_close_checked(explicit);
    if (err != -4) { return result::Result<i64,i64>.Err(5); }
    let recycled = file_open_append("two", 384);
    let failed = file_open_append("missing", 384);
    let last = file_open_append("three", 384);
    if (file_status(recycled) || file_status(last) || file_status(failed) != -2) {
        return result::Result<i64,i64>.Err(6);
    }
    defer mark();
    let x = result::Result<i64,i64>.Err(9)?;
    return result::Result<i64,i64>.Ok(x);
}
fn main() i64 {
    match (probe()) { case Err(n) { return 33 + n; } case Ok(_) { return 1; } }
}
'''
DRIVER = r'''
import importlib
import sys
from unittest.mock import patch

sys.path.insert(0, sys.argv[1])
mod = importlib.import_module("ir.interp")
parse = importlib.import_module("ir.model").parse
ir = sys.stdin.read()
runner = mod.Interp(parse(ir))
if sys.argv[2] == "real":
    sys.exit(runner.call("main", []))
events = []
opened = iter((5, 5, -2, 6))
runner.syscalls["create"] = runner.syscalls["open_append"] = lambda *a: next(opened)
def close(fd):
    events.append(("close", fd))
    return -4 if fd == 5 and events.count(("close", 5)) == 1 else 0
runner.syscalls["close"] = close
results = iter((2, -4, 1, 3, 0, 2, -28))
def write(fd, data):
    if fd == 1:
        events.append(data)
        return len(data)
    assert fd == 5
    events.append(data)
    n = next(results)
    if n < 0:
        raise OSError(-n, "injected")
    return n
with patch.object(mod.os, "write", write):
    assert runner.call("main", []) == 42, events
assert events == [b"ABCD", b"ABCD", b"ABCD", b"BCD", b"ABCD", b"ABCD", b"CD",
                  ("close", 5), b"D", ("close", 6), ("close", 5)], events
'''


def check_os_run(command, work, env, *, ir=None):
    with TemporaryDirectory(prefix="owned writable file ", dir=work) as directory:
        here = Path(directory)
        (here / "replace").write_bytes(b"must disappear")
        (here / "append").write_bytes(b"preserved\x00")
        (here / "protected").write_bytes(b"untouched")
        if os.name == "posix":
            (here / "replace").chmod(0o640)
            (here / "append").chmod(0o644)

        kwargs = {}
        if os.name == "posix":
            kwargs["umask"] = 0o027  # creation mode is filtered, not bypassed
        got = subprocess.run(command, cwd=here, env=env, input=ir,
                             capture_output=True, timeout=20, **kwargs)
        assert (got.returncode, got.stdout, got.stderr) == (42, b"", b""), got
        for name, expected in (("replace", EXPECTED), ("append", b"preserved\x00" + EXPECTED),
                               ("protected", b"untouched"), ("new", EXPECTED),
                               ("new-append", EXPECTED[1:6])):
            assert (here / name).read_bytes() == expected, name
        assert not (here / "no-dir").exists() and not (here / "missing-parent").exists()
        if os.name == "posix":
            assert (here / "replace").stat().st_mode & 0o777 == 0o640
            assert (here / "append").stat().st_mode & 0o777 == 0o644
            assert (here / "new").stat().st_mode & 0o777 == 0o640
            assert (here / "new-append").stat().st_mode & 0o777 == 0o600


def exercise(compiler, root, target, work, *, build, env=None):
    for flags in ((), ("--opt",)):
        exe = build("owned-file-write" + ("-opt" if flags else ""), FIXTURE, *flags)
        check_os_run([exe], work, env)

    options = [] if target is None else ["--target=" + target]
    with TemporaryDirectory(prefix="owned-file-write-", dir=root) as directory:
        source = Path(directory) / "case.zcr"
        args = ["--emit=ir", "--stdlib-root=" + (root / "lib").as_posix(), "--safe", *options]
        command = [compiler, source.relative_to(root).as_posix(), *args]
        fixture = [compiler, FIXTURE.as_posix(), *args]
        real = subprocess.check_output(fixture, cwd=root, env=env, timeout=60)
        host = [sys.executable, "-I", "-B", "-c", DRIVER, str(ROOT)]
        check_os_run([*host, "real"], work, env, ir=real)
        source.write_text(MODEL_SOURCE, encoding="ascii")
        injected = subprocess.check_output(command, cwd=root, env=env, timeout=60)
        subprocess.run([*host, "inject"], input=injected, cwd=work, env=env, timeout=20, check=True)
        for opening, tail, diagnostic in (
            ('file_open_read("a")', 'return file_write(f, b);', "requires a writable file"),
            ('file_open_read("a")', 'return file_write_all(f, b);', "requires a writable file"),
            ('file_open_append("a", 384)', 'return file_read(f, view_mut(b));', "requires a readable file"),
            ('file_open_truncate("a", 384)', 'let alias = f;', "cannot be copied"),
            ('file_open_append("a", 384)', 'return sink(f);', "cannot be copied"),
            ('file_open_append("a", 384)', 'let c = file_close_checked(f); return file_write(f, b);', "after close"),
            ('file_open_append("a", 384)', 'let c = file_close_checked(f); file_close(f);', "after close"),
            ('file_open_truncate("a", 384)', 'file_close(f); let c = file_close_checked(f);', "after close"),
            ('file_open_append("a", 384)', 'return file_close_checked(f);', "let status"),
            ('file_open_append("a", 384)', 'if (1) { let c = file_close_checked(f); }', "direct safe function"),
            ('file_open_truncate("a", "bad")', '', "mode must be integer"),
        ):
            source.write_text('fn sink(v:i64) i64 { return v; }\n'
                              'fn main() i64 { let f = ' + opening + '; var b:[1]u8 = []; ' +
                              tail + ' return 42; }', encoding="ascii")
            got = subprocess.run(command, cwd=root, env=env, capture_output=True, timeout=60)
            assert (got.returncode, got.stdout) == (1, b"") and diagnostic.encode() in got.stderr, got
        print("Writable file owner: native default/opt, real IR bytes, modes and injected I/O/close PASS", flush=True)
