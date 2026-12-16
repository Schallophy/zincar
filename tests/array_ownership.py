"""Black-box ownership oracle; no imports from either compiler implementation."""
import argparse
from pathlib import Path
import subprocess
import tempfile

cases={
'own':('fn main() { var a:[2]u8=[]; a[1]=42; return a[1]; }',None),
'rw':('fn set(r:[]mut u8) { r[0]=42; return 0; } fn main() { var a:[2]u8=[]; let r:[]mut u8=view_mut(a)[1..2]; set(r); return a[1]; }',None),
'ro_direct':('fn main() { let a:[2]u8=[]; a[1]=42; return 0; }','cannot write to read-only'),
'ro_view':('fn main() { var a:[2]u8=[]; var r:[]u8=a; r[0]=42; return 0; }','cannot write to read-only'),
'ro_range':('fn main() { var a:[2]u8=[]; let r:[]mut u8=a[0..2]; return 0; }','cannot initialize writable view'),
'ro_upgrade':('fn main() { let a:[2]u8=[]; let r:[]mut u8=view_mut(a); return 0; }','view_mut requires writable'),
'ro_p':('unsafe fn main() { let a:[2]u8=[]; let p=ptr(a); return 0; }','cannot extract a writable pointer'),
'copy':('fn main() { var a:[2]u8=[]; let b=a; return 0; }','fixed array'),
'rebind':('fn main() { var a:[2]u8=[]; var b:[2]u8=[]; a=b; return 0; }','fixed array ownership'),
'array_param':('fn set(a:[2]u8) { return 0; } fn main() { return 0; }','cannot take fixed array'),
}
cases.update({
 'rw_to_ro':('fn read(a:[]u8) { return a[0]; } fn main() { var a:[2]u8=[]; a[0]=42; return read(view_mut(a)); }',None),
 'ro_to_rw_parameter':('fn write(a:[]mut u8) { a[0]=42; return 0; } fn main() { var a:[2]u8=[]; let r:[]u8=a; return write(r); }','cannot initialize writable view'),
 'ro_to_rw_return':('fn lift(a:[]u8) []mut u8 { return a; } fn main() { return 0; }','cannot initialize writable view'),
 'owner_escape':('fn f() []mut u8 { var a:[2]u8=[]; return view_mut(a); } fn main() { return 0; }','returning a value that points'),
 'field_ro':('struct S { f:[]u8 } unsafe fn touch(s:*S) { s.f[0]=42; } fn main() { return 0; }','cannot write to read-only'),
 'field_upgrade':('struct S { f:[]mut u8 } unsafe fn touch(s:*S, a:[]u8) { s.f=a; } fn main() { return 0; }','cannot initialize writable view'),
 'alloc_rw':('unsafe fn main() { let a:[]mut u8=view_mut(alloc(2)); a[0]=42; return a[0]; }',None),
 'array_return':('fn make() [2]u8 { var a:[2]u8=[]; return a; } fn main() { return 0; }','cannot return fixed array ownership'),
 'empty_views':('fn ro() []u8 { return 0; } fn rw() []mut u8 { return 0; } fn main() { let a:[]u8=0; let b:[]mut u8=0; return 42 + len(a) + len(b) + len(ro()) + len(rw()); }',None),
 'nonzero_not_view':('fn main() { let v:[]mut u8=1; return len(v); }','cannot initialize writable view'),
 'alloc_not_unsafe':('fn main() { let a:[]mut u8=view_mut(alloc(2)); return 0; }','requires explicit unsafe'),
})

def invoke(cmd, data=None):
    return subprocess.run(cmd, input=data, capture_output=True, timeout=30)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("compiler", type=Path)
    p.add_argument("assembler", type=Path)
    p.add_argument("target")
    a = p.parse_args()
    cc, assembler = a.compiler.resolve(), a.assembler.resolve()
    flag = "--target=" + a.target
    with tempfile.TemporaryDirectory(prefix="zincar-own-") as work:
        root = Path(work)

        def build(name, source, opts):
            f = root / (name + ".zcr")
            f.write_text(source + "\n", encoding="utf-8")
            return invoke([cc, f, flag, *opts])

        def assemble(name, result):
            assert result.returncode == 0, (name, result.stderr)
            cas = root / (name + ".cas")
            cas.write_bytes(result.stdout)
            binary = invoke([assembler, cas, flag])
            assert binary.returncode == 0, (name, binary.stderr)
            out = root / (name + (".exe" if a.target == "windows-x86_64" else ".bin"))
            out.write_bytes(binary.stdout)
            out.chmod(0o755)
            return out

        for name, (source, error) in cases.items():
            result = build(name, source, ["--safe"])
            if error is not None:
                assert result.returncode == 1 and not result.stdout and error.encode() in result.stderr, (
                    name, result.returncode, result.stderr)
            else:
                exe = assemble(name, result)
                assert invoke([exe]).returncode == 42, name

        # The freestanding startup signature is scalar-only.
        for opts in ([], ["--safe"]):
            for name, signature, diagnostic in (
                ("ro-entry", "fn main(a: []u8) { return 0; }", b"main cannot take a view"),
                ("rw-entry", "fn main(a: []mut u8) { return 0; }", b"main cannot take a view"),
                ("view-entry-result", "fn main() []u8 { return 0; }", b"main cannot return a view"),
            ):
                result = build(name, signature, opts)
                assert result.returncode == 1 and not result.stdout and diagnostic in result.stderr, result

        # These sources have no proven return origin even when a caller could
        # supply valid storage. They are compile-only rejection checks.
        for opts in ([], ["--safe"]):
            for name, source in (
                ("mutable-descriptor", "fn take(a:[]u8) []u8 { var v=a; return v; } fn main() { return 0; }"),
                ("mutable-alias", "fn take(a:[]u8) []u8 { var v=a; let t=v; return t; } fn main() { return 0; }"),
                ("field-return", "struct S { f:[]u8 } unsafe fn take(s:*S) []u8 { return s.f; } fn main() { return 0; }"),
            ):
                result = build(name, source, opts)
                assert result.returncode == 1 and not result.stdout and b"cannot prove" in result.stderr, result

        # Known local backing is forbidden even without --safe or inside unsafe.
        lifetime = (
            "let a:[2]u8=[42,0]; let v:[]u8=a; return v;",
            "var a:[2]u8=[]; var v:[]mut u8=view_mut(a)[0..0]; v=view_mut(a); return v;",
        )
        for mode, opts in enumerate(([], ["--safe"])):
            borrowed = ("fn keep(a:[]mut u8) []mut u8 { return a; } "
                        "fn main() { var a:[2]u8=[42,0]; return keep(view_mut(a))[0]; }")
            assert invoke([assemble(f"caller-{mode}", build(f"caller-{mode}", borrowed, opts))]).returncode == 42
            for prefix in ("", "unsafe "):
                for body in lifetime:
                    rt = "[]mut u8" if "[]mut" in body else "[]u8"
                    source = prefix + "fn leak() " + rt + " {" + body + "} fn main() { return 0; }"
                    result = build("leak", source, opts)
                    assert result.returncode == 1 and not result.stdout and b"own alloc" in result.stderr, result

        io = ("fn main() { var b:[8]u8=[]; let n=read_view(0,view_mut(b)); "
              "let r:[]u8=b[0..n]; return write_view(1,r) != n; }")
        empty = ("fn main() { var b:[8]u8=[]; "
                 "return read_view(-1,view_mut(b)[0..0]) + write_view(-1,b[0..0]); }")
        bad = "unsafe fn main() { let b:[8]u8=[]; return read_view(0,b); }"
        for mode, opt in enumerate(([], ["--opt"])):
            opts = ["--safe", *opt]
            result = invoke([assemble(f"io-{mode}", build(f"io-{mode}", io, opts))], b"abc")
            assert (result.returncode, result.stdout, result.stderr) == (0, b"abc", b""), result
            result = invoke([assemble(f"empty-{mode}", build(f"empty-{mode}", empty, opts))])
            assert (result.returncode, result.stdout, result.stderr) == (0, b"", b""), result
            result = build("read-ro", bad, opts)
            assert result.returncode == 1 and not result.stdout and b"read-only" in result.stderr
    print(f"Ownership oracle ({a.target}): {len(cases)} core cases and directional I/O passed")


if __name__ == "__main__":
    main()
