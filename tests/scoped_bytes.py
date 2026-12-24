"""Test zero-copy scoped source views and closed escape boundaries."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import platform
import runpy
import os
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
CLI = ROOT / "bin/zincar"
_semantic_entry = None
if __name__ == "__main__" and os.environ.get("ZINCAR_TEST_INSTALLED_SEMANTICS") == "1" and os.environ.get("ZINCAR_NO_NATIVE_DISPATCH") != "1":
    _semantic_module = runpy.run_path(str(ROOT / "tests/generic_functions.py"))
    # Validate/copy before any rejection workers start. The copy is read-only in use.
    _semantic_module["semantic_driver"]()
    _semantic_entry = _semantic_module["semantic_test_argv"]
FIXTURE = ROOT / "tests/fixtures/owned-bytes-view.zcr"
DOC = b'{"name":"Ada","ok":true}'


def run(argv, status=0, output=None):
    if _semantic_entry is not None:
        argv = _semantic_entry(argv)
    p = subprocess.run([str(x) for x in argv], cwd=ROOT, capture_output=True, timeout=120)
    assert p.returncode == status, (argv, p.returncode, p.stdout, p.stderr)
    if output is not None:
        assert (p.stdout, p.stderr) == (output, b""), p
    return p


def reject(work):
    restricted = 'fn use(src: scoped readonly u8[], n:i64) i64 { return len(src)+n; }'
    main = 'fn main() i64 { let b = owned_bytes(); %s return 0; }'
    calls = [
        ('', 'let p = bytes_view(b);', 'only valid as a direct'),
        ('', 'unknown(bytes_view(b));', 'requires a known ordinary'),
        ('fn ordinary(src:readonly u8[]) i64 { return len(src); }', 'ordinary(bytes_view(b));', 'must not escape'),
        (restricted, 'use(bytes_view(b), bytes_reserve(b, 40));', 'in use by a scoped byte view'),
        (restricted, 'use(bytes_view(b), bytes_clear(b));', 'in use by a scoped byte view'),
        (restricted, 'use(bytes_view(b), bytes_release(b));', 'must be a direct statement'),
        (restricted, 'bytes_release(b); use(bytes_view(b), 0);', 'after release'),
        (restricted, 'use(bytes_view(1), 0);', 'expected a named local'),
        ('fn f(src: scoped readonly u8[], out:mut owned_bytes) i64 { return len(src); }',
         'f(bytes_view(b), mut b);', 'in use by a scoped byte view'),
        ('fn dual(a: scoped readonly u8[], b: scoped readonly u8[]) i64 { return len(a)+len(b); }',
         'dual(bytes_view(b), bytes_view(b));', 'in use by a scoped byte view'),
        ('unsafe fn f(src:readonly u8[]) i64 { return len(src); }', 'unsafe { f(bytes_view(b)); }', 'ordinary safe'),
        ('fn f<T>(src: scoped readonly u8[], v:T) T { return v; }', '', 'ordinary safe non-entry'),
        ('fn f(src: scoped u8[]) i64 { return 0; }', '', 'must be scoped readonly u8[]'),
        ('fn f(src: scoped readonly i8[]) i64 { return 0; }', '', 'must be scoped readonly u8[]'),
        (restricted, 'defer use(bytes_view(b), 0);', 'defer accepts only'),
    ]
    cases = [(head + '\n' + main % call, msg) for head, call, msg in calls]
    cases += [
        ('fn f(src: scoped readonly u8[]) readonly u8[] { return src[0..len(src)]; }', 'points into'),
        ('fn relay(src:readonly u8[]) readonly u8[] { return src; } fn f(src: scoped readonly u8[]) readonly u8[] { return relay(src); }', 'points into'),
        ('fn f(src: scoped readonly u8[]) str { unsafe { return ptr(src); } }', 'cannot extract an address'),
        ('fn f(src: scoped readonly u8[]) i64 { unsafe { return ptr(src[0..len(src)]); } }', 'cannot extract an address'),
        ('fn f(src: scoped readonly u8[]) i64 { var alias:readonly u8[] = src; return 0; }', 'must not escape'),
        ('fn f(src: scoped readonly u8[]) i64 { let a = src[0..len(src)]; return 0; }', 'must not escape'),
        ('struct Keep { x:readonly u8[] } fn f(src: scoped readonly u8[]) i64 { var item = Keep { x:src }; return 0; }', 'record values only support'),
        ('var stash:i64 = 0; fn f(src:scoped readonly u8[]) i64 { unsafe { stash=ptr(src); } return 0; }',
         'global variables only accept scalars'),
        ('fn f(src: scoped readonly u8[]) i64 { src[0] = 9; return 0; }', 'read-only'),
        ('fn f(src: scoped readonly u8[]) i64 { src[0..1][0] = 9; return 0; }', 'read-only'),
        ('fn f(src: scoped readonly u8[]) i64 { return read_view(0,src); }', 'writable'),
        ('fn f(src: scoped readonly u8[]) i64 { return missing(src); }', 'Undefined function'),
        ('unsafe fn f(src: scoped readonly u8[]) i64 { return 0; }', 'ordinary safe non-entry'),
        ('fn main(src: scoped readonly u8[]) i64 { return 0; }', 'ordinary safe non-entry'),
    ]
    def check_case(case):
        i, (source, msg) = case
        path = work / f"reject-{i}.zcr"
        path.write_text(source + '\nfn entry() i64 {return 0;}\n' +
                        ('' if 'fn main' in source else 'fn main() i64 {return 0;}\n'), encoding='utf-8')
        for flags in ([], ['--safe', '--opt']):
            p = run([CLI, 'check', path, *flags], status=1)
            assert msg.encode() in p.stderr, (source, p.stderr)
    # Run the first rejection before parallel requests, including on a cold
    # standalone invocation. Sources and both flag modes remain independent.
    numbered = list(enumerate(cases))
    check_case(numbered[0])
    with ThreadPoolExecutor(max_workers=3) as pool:
        list(pool.map(check_case, numbered[1:]))
    for i, code in enumerate(('extern "C" fn f(src: scoped readonly u8[]) i64;',
                              'export "C" fn f(src: scoped readonly u8[]) i64 { return 0; }')):
        path = work / f'ffi-{i}.zcr'
        path.write_text(code + '\n', encoding='utf-8')
        p = run([CLI, 'emit-c-abi', path], status=1)
        assert b'ordinary safe non-entry' in p.stderr, p.stderr


CLEANUP = r'''
use std.result

var trace:i64 = 0;
fn record(v:i64) i64 { trace = trace + v; return 0; }

fn inspect(src:scoped readonly u8[]) result::Result<i64,i64> {
    defer record(src[0]);
    let n = result::Result<i64,i64>.Err(len(src))?;
    return result::Result<i64,i64>.Ok(n);
}

fn main() i64 {
    let b = owned_bytes();
    let text:readonly u8[] = "A";
    if (bytes_append(b, text)) { return 1; }
    match (inspect(bytes_view(b))) {
        case Ok(_) { return 2; }
        case Err(e) { if (e != 1 || trace != 65 || bytes_read(b,0) != 65) { return 3; } }
    }
    if (bytes_reserve(b,4096) || bytes_clear(b)) { return 4; }
    bytes_release(b);
    return 42;
}
'''


def main():
    with tempfile.TemporaryDirectory(prefix="zincar scoped byte views ") as d:
        work = Path(d)
        exe = work / 'positive'
        for flags in ([], ['--opt']):
            run([CLI, 'build', FIXTURE, '--safe', *flags, '-o', exe])
            run([exe], 42, DOC)
        if shutil.which('clang') and sys.platform != 'win32':
            for flags in ([], ['--opt']):
                run([CLI, 'build', FIXTURE, '--safe', '--backend=llvm', *flags, '-o', exe])
                run([exe], 42, DOC)
        host = "aarch64" if sys.platform == "darwin" and platform.machine() == "arm64" else ""
        compiler = ROOT / (".build/zincar1." + host if host else ".build/zincar1")
        ir = work / "positive.ir"
        ir.write_bytes(run([compiler, FIXTURE, "--emit=ir", "--safe",
                            "--stdlib-root=" + str(ROOT / "lib")]).stdout)
        run([sys.executable, '-B', '-m', 'ir.interp', ir], 42, DOC)
        cleanup = work / "cleanup.zcr"
        cleanup.write_text(CLEANUP, encoding="utf-8")
        run([CLI, "build", cleanup, "--safe", "--opt", "-o", exe])
        run([exe], 42, b"")
        reject(work)
    print("SCOPED BYTES PASS: checked zero-copy JSON and IO; negative escape and owner access paths")


if __name__ == '__main__':
    main()
