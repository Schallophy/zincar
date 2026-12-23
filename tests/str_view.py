"""Scoped runtime text views with actual CLI input and IR pointer-identity evidence."""
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
SOURCE = '''use std.args
use std.io

fn size(bytes: scoped readonly u8[]) i64 { return len(bytes); }
fn byte(bytes: scoped readonly u8[]) i64 { return bytes[0]; }
fn inspect(bytes: scoped readonly u8[]) i64 {
    if (io::write_all(io::STDOUT, bytes) != len(bytes)) { return -5; }
    let text: readonly u8[] = "A\u8bcd😀Z";
    for (var i = 0; i + len(bytes) <= len(text); i = i + 1) {
        var j = 0;
        while (j < len(bytes) && text[i + j] == bytes[j]) { j = j + 1; }
        if (j == len(bytes)) { return i; }
    }
    return -1;
}

fn main() i64 {
    let runtime = args::get(1);
    let stable = runtime;
    let missing: str = args::get(-1);
    let empty = "";
    let nul: str = 0;
    let terminated = "x\\0tail";
    if (missing != 0 || empty == 0 || size(str_view(missing)) || size(str_view(empty)) ||
        size(str_view(nul)) || size(str_view(0)) || size(str_view(args::get(99)))) { return 1; }
    if (size(str_view(terminated)) != 1 || byte(str_view("\\xff")) != 255) { return 2; }
    if (stable == 0 && size(str_view(stable)) == 0) { return 3; }
    return inspect(str_view(stable)) + 43;
}
'''

# The standalone interpreter CLI takes integer parameters, so inject the same
# compiler-owned startup snapshot layout that the native entry point builds.
# Observe both the byte scan and output with the real interpreter.
IR_DRIVER = r'''
import importlib
import sys
sys.path.insert(0, sys.argv[1])
ir_impl = importlib.import_module("ir.interp")
Interp, Memory = ir_impl.Interp, ir_impl.Memory
parse = importlib.import_module("ir.model").parse

class CheckedMemory(Memory):
    def load(self, base, off, width=8):
        assert base + off != 0, "dereferenced null text"
        return super().load(base, off, width)

mod = parse(sys.stdin.read())
for raw, expected in ((None, 3), ("", 43), ("😀", 47), ("missing", 42), ("\u8bcd", 44)):
    m = Interp(mod, CheckedMemory())
    argv = m.mem_floor
    payload = argv + 64
    m.mem.write(payload, b"probe\0")
    m.mem.store(argv, 0, payload)
    n = 1
    if raw is not None:
        encoded = raw.encode("utf-8")
        m.mem.store(argv, 8, payload + 8)
        m.mem.write(payload + 8, encoded + b"\0")
        n += 1
    snap = m.globals[".g2147483647"]
    m.mem.store(snap, 0, n)
    m.mem.store(snap, 8, argv)
    events = []
    def write(fd, p, length):
        events.append((fd, p, m.mem.read(p, length)))
        return length
    m.syscalls["write"] = write
    assert m.call("main", []) == expected, (raw, events)
    want = [] if not raw else [(1, payload + 8, encoded)]
    assert events == want, (raw, events, want)
'''

SIZE = 'fn size(b: scoped readonly u8[]) i64 { return len(b); }\n'
MAIN = 'fn main() i64 { '
FORGED = 'fn forged() str { let x: str = 0; unsafe { let bad: str = 1; return bad; } return x; }\n'
NEGATIVE = (
    (MAIN + 'let b = str_view("x"); return len(b); }', b"direct scoped"),
    ('fn ordinary(b: readonly u8[]) i64 { return len(b); }\n'
     + MAIN + 'return ordinary(str_view("x")); }', b"scoped byte view"),
    ('fn ordinary(b: u8[]) i64 { return len(b); }\n'
     + MAIN + 'return ordinary(str_view("x")); }', b"writable view"),
    ('fn escape(b: scoped readonly u8[]) readonly u8[] { return b; }\n'
     + MAIN + 'escape(str_view("x")); return 0; }', b"returning a value that points"),
    ('fn escape(b: scoped readonly u8[]) i64 { unsafe { return ptr(b); } }\n'
     + MAIN + 'return escape(str_view("x")); }', b"cannot extract"),
    ('fn mutate(b: scoped readonly u8[]) i64 { b[0]=1; return 0; }\n'
     + MAIN + 'return mutate(str_view("x")); }', b"read-only"),
    (SIZE + MAIN + 'var x = "literal"; return size(str_view(x)); }', b"requires proven"),
    (SIZE + MAIN + 'return size(str_view(123)); }', b"expects one str"),
    (SIZE + FORGED + MAIN + 'let text = forged(); return size(str_view(text)); }', b"requires proven"),
    (SIZE + 'fn ordinary(i:i64) str { return "text"; }\n'
     + MAIN + 'return size(str_view(ordinary(0))); }', b"requires proven"),
    (SIZE + 'fn ordinary(t:str) i64 { return size(str_view(t)); }\n'
     + MAIN + 'return ordinary("safe"); }', b"requires proven"),
    (SIZE + 'fn ordinary(i:i64,j:i64) str { return __zcr_arg_text(i); }\n'
     + MAIN + 'return size(str_view(ordinary(0,0))); }', b"requires proven"),
    (SIZE + 'fn ordinary(i:i64) str { return __zcr_arg_text(i+1); }\n'
     + MAIN + 'return size(str_view(ordinary(0))); }', b"requires proven"),
    (SIZE + MAIN + 'let s = "x"; return size(str_view(s+1)); }', b"str_view"),
    (SIZE + MAIN + 'let s = "x"; { var s = "y"; return size(str_view(s)); } }', b"requires proven"),
    (SIZE + 'fn raw() str { unsafe { let p: *u8 = alloc(4); let s: str = p; return s; } }\n'
     + MAIN + 'return size(str_view(raw())); }', b"requires proven"),
)


def exercise(compiler, root, target, work, *, build, cli, env=None):
    source = work / "scoped-text.zcr"
    arg = source.relative_to(root.resolve()) if sys.platform == "win32" else source
    source.write_text(SOURCE, encoding="utf-8")

    def run(args, cwd=root, data=None):
        return subprocess.run(args, cwd=cwd, env=env, capture_output=True, input=data, timeout=60)

    def assert_result(p, expected):
        assert (p.returncode, p.stdout, p.stderr) == expected, p

    cases = (([], (3, b"", b"")), ([""], (43, b"", b"")), (["😀"], (47, "😀".encode(), b"")),
             (["\u8bcd"], (44, "\u8bcd".encode(), b"")), (["missing"], (42, b"missing", b"")))
    flags = ["--safe", "--emit=ir", "--target=" + target, "--stdlib-root=" + (root / "lib").as_posix()]
    for suffix, opts in (("", []), ("-opt", ["--opt"])):
        exe = build("scoped-text" + suffix, arg, *opts)
        for argv, expected in cases:
            assert_result(run([exe, *argv], cwd=work), expected)
        ir = run([compiler, arg, *flags, *opts])
        assert ir.returncode == 0 and not ir.stderr and b"load1[" in ir.stdout, ir
        assert_result(run([sys.executable, "-I", "-B", "-c", IR_DRIVER, str(ROOT)], data=ir.stdout),
                      (0, b"", b""))
    if cli is not None:
        assert_result(run([*cli, "run", "--safe", arg, "--", "😀"]), (47, "😀".encode(), b""))

    for text, error in NEGATIVE:
        source.write_text(text, encoding="utf-8")
        got = run([compiler, arg, *flags])
        assert got.returncode == 1 and not got.stdout and error in got.stderr, (text, got)
    source.write_text(SIZE + MAIN + 'return size(str_view("x")); }', encoding="utf-8")
    unchecked = run([compiler, arg, *flags[1:]])
    assert unchecked.returncode == 1 and b"requires checked safe code" in unchecked.stderr, unchecked

    fake = work / "not-standard.zcr"
    fake.write_text('module args;\npub fn get(i:i64) str { unsafe { let bad: str=1; return bad; } }',
                    encoding="ascii")
    source.write_text('use args\n' + SIZE + MAIN +
                      'let s=args::get(1); return size(str_view(s)); }', encoding="ascii")
    got = run([compiler, arg, *flags, "--module-source=" + fake.as_posix()])
    assert got.returncode == 1 and not got.stdout and b"requires proven" in got.stderr, got
    source.write_text('extern "C" fn foreign() i64;\n'
                      'fn opaque() str { unsafe { let s: str = foreign(); return s; } }\n' +
                      SIZE + 'export "C" fn entry() i64 { return size(str_view(opaque())); }',
                      encoding="ascii")
    ffi = run([compiler, arg, "--safe", "--target=linux-x86_64", "--emit=elf-asm",
               "--c-abi", flags[-1]])
    assert ffi.returncode == 1 and not ffi.stdout and b"requires proven" in ffi.stderr, ffi
    print("Scoped runtime str bytes: native/IR, stable pointer use, null/empty, and rejection PASS", flush=True)
