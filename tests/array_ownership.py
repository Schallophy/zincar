"""Black-box ownership oracle; no imports from either compiler implementation."""
import argparse
from pathlib import Path
import subprocess
import tempfile

cases={
'own':('fn main() { var a:[2]u8=[]; a[1]=42; return a[1]; }',None),
'rw':('fn set(r:u8[]) { r[0]=42; return 0; } fn main() { var a:[2]u8=[]; let r:u8[]=a[1..2]; set(r); return a[1]; }',None),
'ro_direct':('fn main() { let a:[2]u8=[]; a[1]=42; return 0; }','cannot write to read-only'),
'ro_view':('fn main() { var a:[2]u8=[]; var r:readonly u8[]=a; r[0]=42; return 0; }','cannot write to read-only'),
'ro_range':('fn main() { var a:[2]u8=[]; let r:u8[]=a[0..2]; return 42; }',None),
'ro_upgrade':('fn main() { let a:[2]u8=[]; let r:u8[]=a; return 0; }','cannot initialize writable view'),
'ro_p':('unsafe fn main() { let a:[2]u8=[]; let p=ptr(a); return 0; }','cannot extract a writable pointer'),
'copy':('fn main() { var a:[2]u8=[]; let b=a; return 0; }','fixed array'),
'rebind':('fn main() { var a:[2]u8=[]; var b:[2]u8=[]; a=b; return 0; }','fixed array ownership'),
'array_param':('fn set(a:[2]u8) { return 0; } fn main() { return 0; }','cannot take fixed array'),
}
cases.update({
 'loop_pointer_escape':('fn leak() *u8 { var x:*u8=0; var y:*u8=0; var i=0; while (i<2) { y=x; unsafe { x=alloc(8); } i=i+1; } return y; } fn main() { return 0; }','own alloc'),
 'loop_scalar_escape':('fn leak() i64 { var x=0; var y=0; var i=0; while (i<2) { y=x; unsafe { x=alloc(8); } i=i+1; } return y; } fn main() { return 0; }','own alloc'),
 'for_loop_escape':('fn leak() *u8 { var x:*u8=0; var y:*u8=0; for (var i=0; i<2; i=i+1) { y=x; unsafe { x=alloc(8); } } return y; } fn main() { return 0; }','own alloc'),
 'loop_inner_escape':('fn leak() *u8 { var x:*u8=0; var i=0; while (i<2) { var inner=x; unsafe { x=alloc(8); } i=i+1; if (i==2) { return inner; } } return 0; } fn main() { return 0; }','own alloc'),
 'loop_global_escape':('var g=0; fn leak() { var x=0; var i=0; while (i<2) { g=x; unsafe { x=alloc(8); } i=i+1; } } fn main() { leak(); return g; }','storing an address from this function'),
 'array_str_escape':('fn leak() str { var a:[1]str=["ok"]; unsafe { var b:[4]u8=[]; a[0]=ptr(b); } return a[0]; } fn main() { return 0; }','own alloc'),
 'array_i64_escape':('fn leak() i64 { var a:[1]i64=[0]; unsafe { var b:[4]u8=[]; a[0]=ptr(b); } return a[0]; } fn main() { return 0; }','own alloc'),
 'array_loop_escape':('fn leak() i64 { var a:[1]i64=[0]; var x=0; var i=0; while (i<2) { a[0]=x; unsafe { x=alloc(8); } i=i+1; } return a[0]; } fn main() { return 0; }','own alloc'),
 'array_global_escape':('var g=0; fn leak() { var a:[1]i64=[0]; unsafe { var b:[4]u8=[]; a[0]=ptr(b); } g=a[0]; } fn main() { leak(); return g; }','storing an address from this function'),
 'field_str_escape':('struct S { s:str, n:i64 } fn leak() str { var p:*S=0; var x:str=0; unsafe { p=alloc(sizeof(S)); var b:[4]u8=[]; p.s=ptr(b); x=p.s; } return x; } fn main() { return 0; }','own alloc'),
 'field_i64_escape':('struct S { n:i64 } fn leak() i64 { var p:*S=0; var x=0; unsafe { p=alloc(sizeof(S)); var b:[4]u8=[]; p.n=ptr(b); x=p.n; } return x; } fn main() { return 0; }','own alloc'),
 'loop_static_positive':('fn pick() str { var a:[2]str=["ok","no"]; var y:str="no"; var i=0; while (i<2) { y=a[0]; i=i+1; } return y; } fn main() { if (len(pick()) != 2) { return 0; } return 42; }',None),
 'field_static_positive':('struct S { n:i64 } fn ok() i64 { var p:*S=0; var x=0; unsafe { p=alloc(sizeof(S)); p.n=40; x=p.n; } return x+2; } fn main() { return ok(); }',None),
 'rw_to_ro':('fn read(a:readonly u8[]) { return a[0]; } fn main() { var a:[2]u8=[]; a[0]=42; return read(a); }',None),
 'direct_rw':('fn set(r:u8[]) { r[1]=42; return 0; } fn main() { var a:[2]u8=[]; set(a); return a[1]; }',None),
 'range_rw':('fn main() { var a:[2]u8=[]; let r = a[0..2]; r[1]=42; return a[1]; }',None),
 'let_range_upgrade':('fn main() { let a:[2]u8=[]; let r:u8[]=a[0..1]; return 0; }','cannot initialize writable view'),
 'ro_range_upgrade':('fn main() { var a:[2]u8=[]; let ro:readonly u8[]=a; let r:u8[]=ro[0..2]; return 0; }','cannot initialize writable view'),
 'alloc_ro_write':('unsafe fn main() { let a:readonly u8[]=alloc(2); a[0]=42; return 0; }','cannot write to read-only'),
 'alloc_downgrade':('unsafe fn main() { let rw:u8[]=alloc(2); let ro:readonly u8[]=rw; rw[1]=42; return ro[1]; }',None),
 'old_view_mut':('fn main() { var a:[2]u8=[]; let r=view_mut(a); return 0; }','Undefined function view_mut'),
 'ro_to_rw_parameter':('fn write(a:u8[]) { a[0]=42; return 0; } fn main() { var a:[2]u8=[]; let r:readonly u8[]=a; return write(r); }','cannot initialize writable view'),
 'ro_to_rw_return':('fn lift(a:readonly u8[]) u8[] { return a; } fn main() { return 0; }','cannot initialize writable view'),
 'owner_escape':('fn f() u8[] { var a:[2]u8=[]; return a; } fn main() { return 0; }','returning a value that points'),
 'field_ro':('struct S { f:readonly u8[] } unsafe fn touch(s:*S) { s.f[0]=42; } fn main() { return 0; }','cannot write to read-only'),
 'field_upgrade':('struct S { f:u8[] } unsafe fn touch(s:*S, a:readonly u8[]) { s.f=a; } fn main() { return 0; }','cannot initialize writable view'),
 'alloc_rw':('unsafe fn main() { let a:u8[]=alloc(2); a[0]=42; return a[0]; }',None),
 'array_return':('fn make() [2]u8 { var a:[2]u8=[]; return a; } fn main() { return 0; }','cannot return fixed array ownership'),
 'empty_views':('fn ro() readonly u8[] { return 0; } fn rw() u8[] { return 0; } fn main() { let a:readonly u8[]=0; let b:u8[]=0; return 42 + len(a) + len(b) + len(ro()) + len(rw()); }',None),
 'nonzero_not_view':('fn main() { let v:u8[]=1; return len(v); }','cannot initialize writable view'),
 'alloc_not_unsafe':('fn main() { let a:u8[]=alloc(2); return 0; }','requires an unsafe context'),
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
                ("ro-entry", "fn main(a: readonly u8[]) { return 0; }", b"main cannot take a view"),
                ("rw-entry", "fn main(a: u8[]) { return 0; }", b"main cannot take a view"),
                ("view-entry-result", "fn main() readonly u8[] { return 0; }", b"main cannot return a view"),
            ):
                result = build(name, signature, opts)
                assert result.returncode == 1 and not result.stdout and diagnostic in result.stderr, result

        # These sources have no proven return origin even when a caller could
        # supply valid storage. They are compile-only rejection checks.
        for opts in ([], ["--safe"]):
            for name, source in (
                ("mutable-descriptor", "fn take(a:readonly u8[]) readonly u8[] { var v=a; return v; } fn main() { return 0; }"),
                ("mutable-alias", "fn take(a:readonly u8[]) readonly u8[] { var v=a; let t=v; return t; } fn main() { return 0; }"),
                ("field-return", "struct S { f:readonly u8[] } unsafe fn take(s:*S) readonly u8[] { return s.f; } fn main() { return 0; }"),
            ):
                result = build(name, source, opts)
                assert result.returncode == 1 and not result.stdout and b"cannot prove" in result.stderr, result

        # Known local backing is forbidden even without --safe or inside unsafe.
        lifetime = (
            "let a:[2]u8=[42,0]; let v:readonly u8[]=a; return v;",
            "var a:[2]u8=[]; var v:u8[]=a[0..0]; v=a; return v;",
        )
        for mode, opts in enumerate(([], ["--safe"])):
            borrowed = ("fn keep(a:u8[]) u8[] { return a; } "
                        "fn main() { var a:[2]u8=[42,0]; return keep(a)[0]; }")
            assert invoke([assemble(f"caller-{mode}", build(f"caller-{mode}", borrowed, opts))]).returncode == 42
            for prefix in ("", "unsafe "):
                for body in lifetime:
                    rt = "readonly u8[]" if "readonly " in body else "u8[]"
                    source = prefix + "fn leak() " + rt + " {" + body + "} fn main() { return 0; }"
                    result = build("leak", source, opts)
                    assert result.returncode == 1 and not result.stdout and b"own alloc" in result.stderr, result

        io = ("fn main() { var b:[8]u8=[]; let n=read_view(0,b); "
              "let r:readonly u8[]=b[0..n]; return write_view(1,r) != n; }")
        empty = ("fn main() { var b:[8]u8=[]; "
                 "return read_view(-1,b[0..0]) + write_view(-1,b[0..0]); }")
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
