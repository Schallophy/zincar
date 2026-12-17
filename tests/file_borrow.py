"""Native and real interpreter File loan behavior and the migrated public filter."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
INPUT = b"A\x00\r\xffE"
WRITE = b"\x00\r\xff"

# Run the actual OS operations, then watch descriptor closures to prove that
# the ? return and successive reborrows did not end the caller's ownership.
MODEL = r'''
import importlib
import sys
sys.path.insert(0, sys.argv[1])
Impl = importlib.import_module("ir.interp")
parse = importlib.import_module("ir.model").parse
machine = Impl.Interp(parse(sys.stdin.read()))
events = []
names = {}
def observe(name):
    delegate = machine.syscalls[name]
    def open_file(path, flags):
        fd = delegate(path, flags)
        if fd >= 0:
            names[fd] = machine.mem.cstr(path)
        return fd
    machine.syscalls[name] = open_file
observe("open")
observe("create")
def observe_close():
    close = machine.syscalls["close"]
    def track(fd):
        events.append(names[fd])
        return close(fd)
    machine.syscalls["close"] = track
observe_close()
write = machine.syscalls["write"]
def track_write(fd, address, size):
    if fd == 1:
        events.append("defer")
    return write(fd, address, size)
machine.syscalls["write"] = track_write
assert machine.call("main", []) == 42, events
assert events == ["defer", "output", "input"], events
'''

READ = 'fn pull(f: mut File(read)) i64 { return file_status(f); }\n'
WRITE_SIG = 'fn push(f: mut File(write)) i64 { return file_status(f); }\n'
OPEN = 'let f = file_open_read("input"); '
BODY = 'fn main() i64 { '
NEGATIVE = (
    (READ + BODY + OPEN + 'return pull(f); }', "requires mut owner"),
    (READ + BODY + OPEN + 'file_close(f); return pull(mut f); }', "after close"),
    (WRITE_SIG + BODY + OPEN + 'return push(mut f); }', "access mode mismatch"),
    (READ + BODY + 'let f = file_open_append("output", 384); return pull(mut f); }', "access mode mismatch"),
    ('fn two(a: mut File(read), b: mut File(read)) i64 { return 0; } '
     + BODY + OPEN + 'return two(mut f, mut f); }', "mutably borrowed"),
    ('fn two(a: mut File(read), b: i64) i64 { return b; } '
     + BODY + OPEN + 'return two(mut f, file_status(f)); }', "mutably borrowed"),
    (READ + 'fn two(a: mut File(read), b: i64) i64 { return b; } '
     + BODY + OPEN + 'return two(mut f, pull(mut f)); }', "mutably borrowed"),
    ('fn pull(f: mut File(read)) i64 { file_close(f); return 0; } ' + BODY + 'return 0; }',
     "cannot close a borrowed file"),
    ('fn pull(f: mut File(read)) i64 { let err = file_close_checked(f); return err; } '
     + BODY + 'return 0; }', "cannot close a borrowed file"),
    ('fn pull(f: mut File(read)) i64 { var b:[1]u8=[]; return file_write(f, b); } '
     + BODY + 'return 0; }', "requires a writable file"),
    ('fn pull(f: mut File(write)) i64 { var b:[1]u8=[]; return file_read(f, view_mut(b)); } '
     + BODY + 'return 0; }', "requires a readable file"),
    ('fn pull(f: mut File(read)) i64 { let alias=f; return alias; } ' + BODY + 'return 0; }',
     "borrowed file cannot be copied"),
    ('fn pull(f: mut File(read)) i64 { return f; } ' + BODY + 'return 0; }',
     "borrowed file cannot be copied"),
    ('fn pull(f: mut File(read)) i64 { f=f; return 0; } ' + BODY + 'return 0; }',
     "borrowed file cannot be copied"),
    ('struct Cell { x:i64 } '
     'fn pull(f: mut File(read)) i64 { let box = Cell{x:f}; return box.x; } '
     + BODY + 'return 0; }', "borrowed file cannot be copied"),
    ('fn pull(f: mut File(read)) i64 { unsafe { return sys_close(f); } } '
     + BODY + 'return 0; }', "borrowed file cannot be copied"),
    (READ + BODY + OPEN + 'defer pull(mut f); return 0; }', "defer cannot capture"),
    ('unsafe ' + READ + BODY + 'return 0; }', "ordinary safe non-entry"),
    ('fn main(f: mut File(read)) i64 { return 0; }', "ordinary safe non-entry"),
    ('fn pick<T>(f: mut File(read), x:T) T { return x; } ' + BODY + 'return 0; }', "ordinary safe non-entry"),
    (BODY + OPEN + 'return missing(mut f); }', "known ordinary Zincar function"),
    (BODY + OPEN + 'return file_status(mut f); }', "expected a named local file owner"),
    ('fn pull(f: mut File(unknown)) i64 { return 0; } ' + BODY + 'return 0; }', "must be read or write"),
)


def check_run(argv, work, env, ir=None):
    with TemporaryDirectory(prefix="file borrow work ", dir=work) as directory:
        here = Path(directory)
        (here / "input").write_bytes(INPUT)
        result = subprocess.run(argv, cwd=here, env=env, input=ir, capture_output=True, timeout=30)
        code = 42 if ir is None else 0
        assert (result.returncode, result.stdout, result.stderr) == (code, b"D", b""), result
        assert (here / "output").read_bytes() == WRITE


def check_filter(exe, work, env):
    def run(payload, expected):
        path = work / "binary input !"
        path.write_bytes(payload)
        for arg, data in ((path, b""), ("-", payload)):
            got = subprocess.run([exe, "keep", arg], cwd=work, env=env,
                                 input=data, capture_output=True, timeout=20)
            assert (got.returncode, got.stdout, got.stderr) == expected, (arg, got)

    # CR is byte 8191 of the first block, LF the first byte of the next.
    split = b"keep" + b"x" * (8191 - 4)
    run(split + b"\r\ndiscard\r\nkeep!\x00\xff\r",
        (0, split + b"\nkeep!\x00\xff\r\n", b""))
    long = b"keep" + b"y" * (96 * 1024 - 4)
    run(long + b"\r\nkeep tail", (0, long + b"\nkeep tail\n", b""))
    run(b"keep good\n" + b"x" * 262145 + b"\nkeep not reached\n",
        (1, b"keep good\n", b"line-filter: line exceeds 262144 bytes\n"))
    run(b"", (0, b"", b""))
    missing = "not-a-directory/missing"
    got = subprocess.run([exe, "keep", missing], cwd=work, env=env, capture_output=True, timeout=20)
    assert (got.returncode, got.stdout, got.stderr) == (
        1, b"", b"line-filter: cannot open " + missing.encode("ascii") + b"\n"), got


def exercise(compiler, root, target, work, fixture, *, build, env=None):
    for flags in ((), ("--opt",)):
        suffix = "-opt" if flags else ""
        check_run([build("file-borrow" + suffix, fixture, *flags)], work, env)
    options = [] if target is None else ["--target=" + target]
    args = ["--emit=ir", "--stdlib-root=" + (root / "lib").as_posix(), "--safe", *options]
    host = [sys.executable, "-I", "-B", "-c", MODEL, str(ROOT)]
    for flags in ((), ("--opt",)):
        ir = subprocess.check_output([compiler, fixture.as_posix(), *args, *flags], cwd=root, env=env, timeout=60)
        check_run(host, work, env, ir=ir)
    with TemporaryDirectory(prefix="file-borrow-errors-", dir=root) as directory:
        path = Path(directory) / "case.zcr"
        cmd = [compiler, path.relative_to(root).as_posix(), *args]
        for source, diagnostic in NEGATIVE:
            path.write_text(source, encoding="ascii")
            got = subprocess.run(cmd, cwd=root, env=env, capture_output=True, timeout=60)
            assert (got.returncode, got.stdout) == (1, b"") and diagnostic.encode() in got.stderr, (source, got)
        for prefix, end in (('extern "C" ', ';'), ('export "C" ', ' { return 0; }')):
            path.write_text(prefix + 'fn foreign(f: mut File(read)) i64' + end +
                            '\nfn main() i64 { return 0; }', encoding="ascii")
            cabi = [compiler, path.relative_to(root).as_posix(), "--target=linux-x86_64",
                    "--emit=elf-asm", "--safe", "--c-abi"]
            got = subprocess.run(cabi, cwd=root, env=env, capture_output=True, timeout=60)
            assert got.returncode == 1 and b"ordinary safe non-entry" in got.stderr, got
    print("File borrow: direct/reborrow native+IR, exactly-once cleanup and rejection PASS", flush=True)
