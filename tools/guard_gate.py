"""Build and run guarded native programs from the source-built toolchain."""
import os
from pathlib import Path
import re
import struct
import subprocess
import sys
import tempfile

WIN = "windows-x86_64"
ARM = "macos-aarch64"
TARGETS = ("linux-x86_64", "macos-x86_64", ARM, WIN)
LIMIT = b"zincar: native stack limit exceeded\n"
GUARD = "--stack-guard"

RECURSION = """\
fn visit(n,a,b,c,d,e,f,g,h,i) {
    let data = alloc(16640);
    put64(data, n);
    put64(data + 16632, i);
    if (n == 0) { return a + get64(data + 16632); }
    let v = visit(n - 1,a,b,c,d,e,f,g,h,i);
    if (get64(data) != n) { return 43; }
    return v;
}
fn main() { return visit(DEPTH,40,1,2,3,4,5,6,7,2); }
"""


def invoke(argv, code=0):
    result = subprocess.run(argv, capture_output=True, timeout=60)
    if result.returncode != code:
        raise ValueError(f"{argv}: exit {result.returncode}, expected {code}: {result.stderr!r}")
    return result


def guarded_failure(argv):
    result = invoke(argv, 125)
    if result.stdout or result.stderr != LIMIT:
        raise ValueError(f"wrong stack guard diagnostic: {result.stdout!r}, {result.stderr!r}")


def verify(host, compiler, assembler, runner=()):
    with tempfile.TemporaryDirectory(prefix="zincar-guard-", dir=".") as tmp:
        work = Path(tmp)
        shallow, deep, wide, entry, portable_io = (work / (name + ".zcr") for name in
              ("shallow", "deep", "wide", "entry", "portable-io"))
        shallow.write_text(RECURSION.replace("DEPTH", "8"), encoding="ascii")
        deep.write_text(RECURSION.replace("DEPTH", "100"), encoding="ascii")
        wide.write_text("fn main() { let x = alloc(2097152); put64(x, 42); return get64(x); }\n",
                        encoding="ascii")
        # Extra arguments exercise startup's own bounded outgoing area, not
        # only calls from Zincar functions. The first two startup values are
        # delivered by each OS, and all remaining arguments are zero.
        entry.write_text("fn main(a,b,c,d,e,f,g,h,i,j) { return 42 + j + i + h; }\n",
                         encoding="ascii")
        portable_io.write_text('fn main() { sys_write(1, "ok", 2); return 42; }\n',
                               encoding="ascii")

        def cc(src, target, *opts, code=0):
            return invoke([compiler, str(src), f"--target={target}", *opts], code)

        def image(assembly, target, name):
            cas = work / (name + ".cas")
            exe = work / (name + (".exe" if target == WIN else ".bin"))
            cas.write_bytes(assembly)
            exe.write_bytes(invoke([assembler, str(cas), f"--target={target}"]).stdout)
            exe.chmod(0o755)
            return exe.resolve()

        def execute(exe, code=42):
            return invoke([*runner, str(exe)], code)

        for target in TARGETS:
            protected = cc(shallow, target, "--no-opt", GUARD, "--stack=1MiB").stdout
            default = cc(shallow, target, "--no-opt", "--stack=1MiB").stdout
            assert b"__zcr_stack_limit" not in default
            assert protected == cc(shallow, target, "--no-opt", GUARD, "--stack=1MiB").stdout
            # Inspect before building the images: both the fixed-frame check
            # and the outgoing-argument check must precede stack writes.
            if target == ARM:
                assert re.search(rb"cfn_visit:\n(?:    .*\n)+?    cmp x16, x28\n"
                                 rb"    b.ge #8\n    b __zcr_stack_limit\n    stp x29", protected)
                assert re.search(rb"b __zcr_stack_limit\n    sub sp, sp, #16\n", protected)
                assert b"mov x16, #74" in protected
            else:
                assert re.search(rb"visit:\n    lea r11, \[rsp-\d+\]\n"
                                 rb"    cmp r11, r15\n    jl __zcr_stack_limit\n    push rbp", protected)
                assert re.search(rb"jl __zcr_stack_limit\n(?:    .*\n){0,2}    sub rsp, (?:32|80)\n",
                                 protected)
            if target == WIN:
                assert b"callimp VirtualQuery" in protected
                assert b"jl __zcr_stack_limit\n    push rbp\n    mov rbp, rsp\n" in protected
                assert b"call __zincar_win_probe" in protected
                denied = cc(portable_io, target, GUARD, code=1)
                assert not denied.stdout and b"cannot bound Win32 primitives" in denied.stderr
            else:
                assert b"VirtualQuery" not in protected
            positive = image(protected, target, target + "-small")
            overflow = image(cc(deep, target, GUARD, "--stack=1MiB", "--opt").stdout,
                             target, target + "-limited")
            if target == WIN:
                raw = positive.read_bytes()
                pe, = struct.unpack_from("<I", raw, 0x3C)
                assert raw[pe:pe + 4] == b"PE\0\0"
                assert struct.unpack_from("<QQ", raw, pe + 24 + 72) == (1048576, 65536)
            if target == host:
                execute(positive)
                for _ in range(3):
                    guarded_failure([*runner, str(overflow)])
                more = image(cc(deep, target, GUARD, "--stack=4MiB", "--opt").stdout,
                             target, target + "-enough")
                execute(more)
                extra_args = image(cc(entry, target, "--no-opt", GUARD).stdout, target, target + "-entry")
                execute(extra_args)
                if target != WIN:
                    io = image(cc(portable_io, target, "--no-opt", GUARD).stdout, target, target + "-io")
                    assert execute(io).stdout == b"ok"
                    # Execute generated stat/getdents helpers, not just a
                    # raw write syscall on this host.
                    listing = image(cc(Path("examples/dir.zcr"), target, "--no-opt", GUARD, "--safe").stdout,
                                    target, target + "-dir")
                    execute(listing, 7)
                    sample = work / "stat-input"
                    sample.write_bytes(b"guarded")
                    stat = work / "stat.zcr"
                    stat.write_text(f"""
fn main() {{
    let buf = alloc(32);
    if (sys_stat("{work.name}/stat-input", buf) != 0) {{ return 2; }}
    if (get64(buf + 8) != 7) {{ return 3; }}
    return 42;
}}
""", encoding="ascii")
                    helper = image(cc(stat, target, "--no-opt", GUARD).stdout, target, target + "-stat")
                    execute(helper)
                    pipe = work / "pipe.zcr"
                    pipe.write_text("""
fn main() {
    let fds = alloc(8);
    if (sys_pipe(fds) != 0) { return 2; }
    let pair = get64(fds);
    let rd = pair & 4294967295;
    let wr = (pair >> 32) & 4294967295;
    let buf = alloc(8);
    if (sys_write(wr, "G", 1) != 1) { return 3; }
    if (sys_read(rd, buf, 1) != 1) { return 4; }
    sys_close(rd);
    sys_close(wr);
    return get8(buf) - 29;
}
""", encoding="ascii")
                    helper = image(cc(pipe, target, "--no-opt", GUARD).stdout, target, target + "-pipe")
                    execute(helper)
            print(f"Stack guard {target}: deterministic emission and pre-write checks"
                  + ("; native 42 and controlled 125" if target == host else ""), flush=True)

        refused = cc(wide, host, "--no-opt", GUARD, "--stack=1MiB", code=1)
        assert not refused.stdout and b"unconditional entry path requires at least" in refused.stderr
        for flag in ("--backend=llvm", "--emit=ir", "--stack-report"):
            bad = cc(shallow, host, flag, GUARD, code=2)
            assert b"--stack-guard requires native assembly output" in bad.stderr

        if not runner:
            out = work / ("published.exe" if host == WIN else "published")
            if host == WIN:
                public = [os.environ["COMSPEC"], "/d", "/c", r"bin\zincar.cmd", "build"]
                stack = ["--stack", "1MiB"]
            else:
                public = [sys.executable, "bin/zincar", "build"]
                stack = ["--stack=1MiB"]
            build = lambda src, *opts: [*public, str(src), "--raw", "-o", str(out), *stack, *opts]
            invoke(build(shallow))
            ordinary = out.read_bytes()
            invoke(build(shallow, GUARD))
            guarded = out.read_bytes()
            assert guarded != ordinary
            failure = invoke(build(wide, GUARD), 1)
            assert b"unconditional entry path requires at least" in failure.stderr
            assert out.read_bytes() == guarded
            execute(out.resolve())
            invoke(build(shallow))
            assert out.read_bytes() == ordinary
            if host != WIN:
                guarded_failure([sys.executable, "bin/zincar", "run", "--native", str(deep), "--raw", GUARD,
                                 *stack, "--opt"])
            print("Public stack guard: option-sensitive build, output preserved on refusal", flush=True)


if __name__ == "__main__":
    try:
        host, compiler, assembler = sys.argv[1:]
        verify(host, Path(compiler).resolve(), Path(assembler).resolve())
    except (AssertionError, OSError, ValueError, subprocess.TimeoutExpired) as exc:
        raise SystemExit(f"Native stack guard verification failed: {exc}") from exc
