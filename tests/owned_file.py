"""Focused native and injected IR checks for the checked local File owner."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
FILE_TRY = Path("tests/fixtures/file-try.zcr")


# Keep interpreter fault injection out of the test driver's import graph.
MODEL = r"""
import importlib
import sys
sys.path.insert(0, sys.argv[1])
Interp = importlib.import_module("ir.interp").Interp
parse = importlib.import_module("ir.model").parse
ir = sys.stdin.read()
runner = Interp(parse(ir))
events = []
opened = iter((4, 4, 5, -2, 6, 7, 8, 9))  # close fails, yet that number is reused
runner.syscalls["open"] = lambda *a: next(opened)
# Explicit close; two ? cleanups; single normal cleanup; two normal
# cleanups; fallthrough cleanup. Errors must not stop later cleanup, retry
# a close, or change the function's return value.
close_results = iter((-4, -5, 0, 0, -4, 0, 0))
def close(fd):
    events.append(fd)
    return next(close_results)
runner.syscalls["close"] = close
runner.syscalls["read"] = lambda *a: (_ for _ in ()).throw(AssertionError("unexpected read"))
runner.syscalls["write"] = lambda fd, ptr, size: events.append("D") or size
assert runner.call("main", []) == 42
assert events == [4, "D", 5, 4, 6, 8, 7, 9], events
"""

TRY_MODEL = r"""
import importlib
import sys
sys.path.insert(0, sys.argv[1])
Interp = importlib.import_module("ir.interp").Interp
parse = importlib.import_module("ir.model").parse
runner = Interp(parse(sys.stdin.read()))
events = []

def scalar(name, values):
    results = iter(values)
    def call(*args):
        events.append((name, *args))
        return next(results)
    return call

open_results = iter((10, -2, 11, 13))
def open_read(*args):
    fd = next(open_results)
    events.append(("open", fd))
    return fd

write_results = iter((1, -4, 1, -28))
def write(fd, ptr, size):
    data = bytes(runner.mem.load(ptr, i, 1) for i in range(size))
    events.append(("write", fd, data))
    if fd == 1:
        return size
    return next(write_results)

runner.syscalls["open"] = open_read
runner.syscalls["create"] = lambda *args: events.append(("create", 12)) or 12
runner.syscalls["open_append"] = lambda *args: events.append(("append", 14)) or 14
runner.syscalls["read"] = lambda fd, ptr, size: read(fd, size)
read = scalar("read", (-4, 0))
runner.syscalls["write"] = write
runner.syscalls["close"] = scalar("close", (-5, -5, -5, -5, 0))
assert runner.call("main", []) == 42, events
assert events == [
    ("open", 10), ("open", -2), ("close", 10),
    ("open", 11), ("read", 11, 1), ("write", 1, b"D"), ("close", 11),
    ("create", 12), ("write", 12, b"ab"), ("write", 12, b"ab"),
    ("write", 12, b"ab"), ("write", 12, b"b"), ("close", 12),
    ("open", 13), ("append", 14), ("read", 13, 1), ("close", 14), ("close", 13),
], events
"""


def check_try_native(work, build, *, env=None):
    source = work / "bytes-in"
    output = work / "bytes-out"
    missing = work / "bytes-missing"
    for suffix, flags in (("", ()), ("-opt", ("--opt",))):
        exe = build("file-try" + suffix, FILE_TRY, *flags)
        for payload in (b"", bytes(range(256)) * 100):
            source.write_bytes(payload)
            output.write_bytes(b"truncation sentinel")
            result = subprocess.run([exe, source, output], cwd=work, env=env, capture_output=True, timeout=20)
            assert (result.returncode, result.stdout, result.stderr) == (0, b"", b""), result
            assert output.read_bytes() == payload
        result = subprocess.run([exe, missing, output], cwd=work, env=env, capture_output=True, timeout=20)
        assert (result.returncode, result.stdout, result.stderr) == (2, b"", b""), result
        assert output.read_bytes() == payload  # input failure did not reach truncate
        result = subprocess.run([exe, source, missing / "child"], cwd=work, env=env, capture_output=True, timeout=20)
        assert (result.returncode, result.stdout, result.stderr) == (2, b"", b""), result


def check_native():
    import resource  # POSIX-only descriptor ceiling; portable checks run below.
    cli = ROOT / "bin/zincar"
    with TemporaryDirectory(prefix="zincar-local-file-") as d:
        work = Path(d)
        a, b = work / "a", work / "b"
        a.write_bytes(b"*")
        b.write_bytes(b"skip")
        exe = work / "owned"
        for flags in ([], ["--opt"]):
            subprocess.run([cli, "build", ROOT / "tests/fixtures/owned-file.zcr",
                            "--safe", *flags, "-o", exe], check=True)
            got = subprocess.run([exe, a, b], capture_output=True)
            assert (got.returncode, got.stdout, got.stderr) == (42, b"D", b""), got
        stress = work / "reuse.zcr"
        stress.write_text('''import "std:args";
import "std:result";
fn probe(path:str) i64 {
    let file = file_open_read(path);
    return file_status(file);
}
fn probe_error(path:str) result::Result<i64,i64> {
    let first = file_open_read(path);
    let second = file_open_read(path);
    if (file_status(first) || file_status(second)) {
        return result::Result<i64,i64>.Err(7);
    }
    let value = result::Result<i64,i64>.Err(19)?;
    return result::Result<i64,i64>.Ok(value);
}
fn main() i64 {
    for (var i = 0; i < 100; i = i + 1) {
        if (probe(args::get(1)) != 0) { return 7; }
        match (probe_error(args::get(1))) {
            case Err(n) { if (n != 19) { return 8; } }
            case Ok(_) { return 9; }
        }
    }
    return 42;
}
''')
        reuse = work / "reuse"

        def small_limit():
            _, hard = resource.getrlimit(resource.RLIMIT_NOFILE)
            resource.setrlimit(resource.RLIMIT_NOFILE, (24, hard))

        for flags in ([], ["--opt"]):
            subprocess.run([cli, "build", stress, "--safe", *flags, "-o", reuse], check=True)
            got = subprocess.run([reuse, a], preexec_fn=small_limit, capture_output=True)
            assert (got.returncode, got.stdout, got.stderr) == (42, b"", b""), got
        def build(name, source, *flags):
            exe = work / name
            subprocess.run([cli, "build", source, "--safe", *flags, "-o", exe], cwd=ROOT, check=True, timeout=90)
            return exe

        check_try_native(work, build)
        payload = bytes(range(256)) * 100
        a.write_bytes(payload)
        for name in ("file-copy", "file-read-all"):
            example = work / name
            subprocess.run([cli, "build", ROOT / "examples" / (name + ".zcr"),
                            "--safe", "--opt", "-o", example], check=True)
            got = subprocess.run([example, a], capture_output=True)
            assert (got.returncode, got.stdout, got.stderr) == (0, payload, b""), got



def exercise(compiler, root, target, *, env=None):
    with TemporaryDirectory(prefix="owned-file-", dir=root) as d:
        fixture = Path(d) / "fixture.zcr"
        fixture.write_text('''import "std:result";
import "std:io";
fn mark() i64 { return io::write_text(io::STDOUT, "D"); }
fn early() result::Result<i64,i64> {
    let one = file_open_read("one");
    let two = file_open_read("two");
    let bad = file_open_read("missing");
    var byte:[1]u8 = [];
    if (file_status(bad) != -2 || file_read(bad, view_mut(byte)) != -2) {
        return result::Result<i64,i64>.Err(8);
    }
    if (file_read(two, view_mut(byte)[0..0]) != 0) {
        return result::Result<i64,i64>.Err(9);
    }
    defer mark();
    let nope = result::Result<i64,i64>.Err(3)?;
    return result::Result<i64,i64>.Ok(nope);
}
fn plain(flag:i64) i64 {
    let first = file_open_read("one");
    if (flag) { return 42; }
    let second = file_open_read("two");
    return 42;
}
fn implicit() {
    let file = file_open_read("implicit");
}
fn main() i64 {
    let once = file_open_read("explicit");
    file_close(once);
    let result = early();
    if (plain(1) != 42 || plain(0) != 42) { return 5; }
    implicit();
    match (result) { case Err(n) { return 39 + n; } case Ok(_) { return 5; } }
}
''', encoding="ascii")
        options = [] if target is None else ["--target=" + target]
        command = [compiler, fixture.relative_to(root).as_posix(), "--emit=ir",
                   "--stdlib-root=" + (root / "lib").as_posix(), *options]
        ir = subprocess.check_output([*command, "--safe"], cwd=root, env=env, text=True, timeout=60)
        subprocess.run([sys.executable, "-I", "-B", "-c", MODEL, str(ROOT)],
                       input=ir, cwd=root, env=env, text=True, check=True, timeout=20)
        for tail, diag in (
            ("file_close(f); file_close(f);", "after close"),
            ("file_close(f); return file_status(f);", "after close"),
            ("file_close(f); var b:[1]u8=[]; return file_read(f, view_mut(b));", "after close"),
            ("let other = f;", "file owner cannot be copied"),
            ("return f;", "file owner cannot be copied"),
            ("return sink(f);", "file owner cannot be copied"),
            ("f = f;", "file owner cannot be copied"),
            ("return file_close(f);", "file_close must be a direct statement"),
        ):
            fixture.write_text(
                'fn sink(x:i64) i64 { return x; }\n'
                'fn main() i64 { let f = file_open_read("one"); ' + tail + ' return 42; }',
                encoding="ascii")
            got = subprocess.run([*command, "--safe"], cwd=root, env=env,
                                 capture_output=True, text=True, timeout=60)
            assert (got.returncode, got.stdout) == (1, "") and diag in got.stderr, got
        invalid = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=60)
        assert invalid.returncode and "require --safe" in invalid.stderr, invalid
        for flags in ((), ("--opt",)):
            ir = subprocess.check_output([compiler, FILE_TRY.as_posix(),
                   "--emit=ir", "--safe", "--stdlib-root=" + (root / "lib").as_posix(),
                   *options, *flags], cwd=root, env=env, text=True, timeout=60)
            subprocess.run([sys.executable, "-I", "-B", "-c", TRY_MODEL, str(ROOT)],
                           input=ir, cwd=root, env=env, text=True, check=True, timeout=20)
        for signature, tail, diag in (
            ("i64", 'let f = file_open_read("f")?;', "standard Result with i64 error"),
            ("result::Result<i64,i32>", 'let f = file_open_read("f")?;', "standard Result with i64 error"),
            ("result::Result<i64,i64>", 'f := file_open_read("f")?; let buf: []u8 = "x"; count := file_read(f, buf)?;', "writable byte view"),
            ("result::Result<i64,i64>", 'f := file_open_read("f")?; var buf:[1]u8 = []; count := file_read(f, view_mut(buf)[0..file_status(f)])?;', "mutably borrowed"),
            ("result::Result<i64,i64>", 'f := file_open_read("f")?; let alias = f;', "cannot be copied"),
            ("result::Result<i64,i64>", 'f := file_open_read("f")?; f = f;', "cannot be copied"),
            ("result::Result<i64,i64>", 'f := file_open_read("f")?; file_close(f); n := file_status(f)?;', "after close"),
            ("result::Result<i64,i64>", 'f := file_open_read("f")?; file_close(f); file_close(f);', "after close"),
            ("result::Result<i64,i64>", 'let f = file_open_read("f")?; let alias = f;', "cannot be copied"),
            ("result::Result<i64,i64>", 'let f = file_open_read("f")?; let status = file_close_checked(f)?; file_close(f);', "after close"),
            ("result::Result<i64,i64>", 'let f = file_open_read("f")?; let status: i32 = file_status(f)?;', "annotation must be i64"),
        ):
            end = "return 0;" if signature == "i64" else "return " + signature + ".Ok(0);"
            fixture.write_text('import "std:result";\nfn f() ' + signature + " { " + tail + " " +
                               end + " }\nfn main() i64 { return 0; }", encoding="ascii")
            got = subprocess.run([*command, "--safe"], cwd=root, env=env,
                                 capture_output=True, text=True, timeout=60)
            assert (got.returncode, got.stdout) == (1, "") and diag in got.stderr, got
        check_scoped_input(root, command, fixture, env)
        print("File owner: early-exit ordering, automatic close failures, descriptor recycling, alias rejection PASS",
              flush=True)

def check_scoped_input(root, command, fixture, env):
    fixture.write_text('''
fn pull(src: scoped Input, out: []mut u8) i64 {
    return input_read(src, out);
}
fn relay(src: scoped Input) i64 {
    var buf: [1]u8 = [];
    return pull(mut src, view_mut(buf));
}
fn named(path: str) i64 {
    let f = file_open_read(path);
    let n = relay(mut f);
    if (n >= 0 && file_status(f) != 0) { return -99; }
    return n;
}
fn main() i64 {
    if (relay(stdin_input()) != -4 || relay(stdin_input()) != 0) { return 1; }
    if (named("live") != 1 || named("missing") != -13) { return 2; }
    return 42;
}
''', encoding="ascii")
    model = r"""
import importlib
import sys
sys.path.insert(0, sys.argv[1])
Interp = importlib.import_module("ir.interp").Interp
parse = importlib.import_module("ir.model").parse
runner = Interp(parse(sys.stdin.read()))
events = []
def open_file(path, mode):
    name = runner.mem.cstr(path)
    assert mode == 0 and name in ("live", "missing")
    events.append(("open", name))
    return 0 if name == "live" else -13
def read(fd, ptr, count):
    assert fd == 0 and count == 1
    events.append(("read", fd))
    return next(reads)
reads = iter((-4, 0, 1))
runner.syscalls.update(open=open_file, read=read,
                       close=lambda fd: events.append(("close", fd)) or -5)
assert runner.call("main", []) == 42, events
assert events == [("read", 0), ("read", 0), ("open", "live"), ("read", 0),
                  ("close", 0), ("open", "missing")], events
assert not runner.mappings
"""
    for flags in ((), ("--opt",)):
        ir = subprocess.check_output([*command, "--safe", *flags], cwd=root, env=env, text=True, timeout=60)
        subprocess.run([sys.executable, "-I", "-B", "-c", model, str(ROOT)],
                       input=ir, cwd=root, env=env, text=True, check=True, timeout=20)

    base = """
fn pull(src: scoped Input) i64 { return 0; }
fn both(src: scoped Input, f: mut File(read)) i64 { return 0; }
"""
    for code, diag in (
        ('fn main() i64 { return pull(0); }', "scoped Input requires"),
        ('fn main() i64 { let src = stdin_input(); return src; }', "requires a direct scoped Input argument"),
        ('fn main() i64 { return pull(stdin_input(0)); }', "scoped Input requires"),
        ('fn main() i64 { let f = file_open_read("f"); file_close(f); return pull(mut f); }', "after close"),
        ('fn main() i64 { let f = file_open_read("f"); return both(mut f, mut f); }', "mutably borrowed"),
        ('fn main() i64 { let f = file_open_append("f", 384); return pull(mut f); }', "requires a readable file"),
        ('fn fail(src: scoped Input) i64 { let alias = src; return alias; }', "scoped Input cannot be copied"),
        ('fn fail(src: scoped Input) i64 { return src; }', "scoped Input cannot be copied"),
        ('fn fail(src: scoped Input) i64 { src = 0; return 0; }', "scoped Input cannot be copied"),
        ('fn fail(src: scoped Input) i64 { file_close(src); return 0; }', "expected a named local file owner"),
        ('fn fail(src: scoped Input) i64 { return file_write(src, "x"); }', "expected a named local file owner"),
        ('fn fail(src: scoped Input, buf: []u8) i64 { return input_read(src, buf); }', "writable byte view"),
        ('fn fail(src: scoped Input) i64 { defer pull(mut src); return 0; }', "defer cannot capture a scoped Input"),
        ('fn fail(a: scoped Input, b: scoped Input) i64 { return 0; }', "at most one scoped Input"),
        ('unsafe fn fail(src: scoped Input) i64 { return 0; }', "Input parameters require"),
        ('fn main(src: scoped Input) i64 { return 0; }', "Input parameters require"),
    ):
        fixture.write_text(base + code + ("\nfn main() i64 { return 0; }" if "fn main(" not in code else ""), encoding="ascii")
        got = subprocess.run([*command, "--safe"], cwd=root, env=env, capture_output=True, text=True, timeout=60)
        assert (got.returncode, got.stdout) == (1, "") and diag in got.stderr, (code, got)

    fixture.write_text(base + "fn main() i64 { return pull(stdin_input()); }", encoding="ascii")
    got = subprocess.run(command, cwd=root, env=env, capture_output=True, text=True, timeout=60)
    assert got.returncode and "scoped Input requires a checked safe call" in got.stderr, got
    print("Scoped Input: exact reads/close ordering, stdin non-owning and invalid uses rejected", flush=True)


if __name__ == "__main__":
    check_native()
    exercise(ROOT / ".build/test/zincar1", ROOT, None)
    print("File owner: native, forward-order user defer, reverse cleanup, recycling and rejection PASS")
