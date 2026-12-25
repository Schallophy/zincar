"""Verify native stack reports from the fresh source-built compiler."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile

TARGETS = ("linux-x86_64", "macos-x86_64", "macos-aarch64", "windows-x86_64")
MIB = 1024**2


def run(args, code=0):
    result = subprocess.run(args, capture_output=True, timeout=60)
    if result.returncode != code:
        raise ValueError(f"{args}: got exit {result.returncode}, expected {code}: {result.stderr!r}")
    return result


def read_report(data):
    first, *rows = data.decode("ascii").splitlines()
    if first != "native-stack-report 1":
        raise ValueError(f"unexpected stack report: {first!r}")
    info, frames, calls, reasons = {}, {}, [], []
    for row in rows:
        kind, *args = row.split()
        if kind == "frame":
            frames[args[0]] = tuple(map(int, args[1:]))
        elif kind == "call":
            calls.append((args[0], args[1], int(args[2]), int(args[3])))
        elif kind == "unknown_reason":
            reasons.append(args[0])
        else:
            info[kind] = args[0]
    return info, frames, calls, reasons


def verify(host, compiler, assembler):
    with tempfile.TemporaryDirectory(prefix="zincar-frame-", dir=".") as tmp:
        work = Path(tmp)
        branch = work / "branch.zcr"
        branch.write_text("""
fn light(v) {
    let b = alloc(2048);
    put64(b, v);
    return get64(b);
}
fn deep(a,b,c,d,e,f,g,h,i,j) {
    let v = alloc(32768);
    put64(v, a + j);
    return get64(v);
}
fn main(h) {
    if (h) { return deep(40,1,2,3,4,5,6,7,8,2); }
    return light(42);
}
""", encoding="ascii")
        recursive = work / "recursive.zcr"
        recursive.write_text("""
fn visit(n) {
    if (n == 0) { return 42; }
    return visit(n - 1);
}
fn main() { return visit(4); }
""", encoding="ascii")
        boundary = work / "boundary.zcr"
        boundary.write_text('fn main() { return sys_write(1, "x", 1); }\n', encoding="ascii")
        mixed = work / "mixed.zcr"
        mixed.write_text("""
fn large() { let b = alloc(2097152); put64(b, 42); return get64(b); }
fn main(h) { if (h & 1) { return large(); } return 42; }
""", encoding="ascii")
        wide = work / "wide.zcr"
        # The direct first call is assured. Its own fixed frame alone is over
        # 1 MiB. This source is executed only with a sufficient explicit cap.
        wide.write_text("""
fn wide() { let b = alloc(2097152); put64(b, 42); return get64(b); }
fn main() { return wide(); }
""", encoding="ascii")

        def cc(src, target, *opts, code=0):
            return run([compiler, str(src), f"--target={target}", *opts], code)

        def execute(src, target, *opts):
            asm = work / (src.stem + ".cas")
            asm.write_bytes(cc(src, target, *opts).stdout)
            # Rewriting an ad-hoc-signed Mach-O under the same inode can
            # leave stale platform signature state; use a fresh image per case.
            exe = work / (src.stem + (".exe" if target == "windows-x86_64" else ".bin"))
            exe.write_bytes(run([assembler, str(asm), f"--target={target}"]).stdout)
            exe.chmod(0o755)
            run([str(exe.resolve())], 42)

        for target in TARGETS:
            raw = cc(branch, target, "--stack-report", "--no-opt").stdout
            if raw != cc(branch, target, "--stack-report", "--no-opt").stdout:
                raise ValueError(f"{target}: nondeterministic native report")
            info, frames, calls, reasons = read_report(raw)
            assert info["target"] == target and int(info["reserve_bytes"]) == 32*MIB
            path = {(a,b): n+extra for a,b,n,extra in calls}
            assert path["main","deep"] > path["main","light"]
            # This checks branch max plus the actual call-site depths, not the
            # sum of mutually exclusive child frames.
            peak = max(frames["<entry>"][1], path["<entry>","main"] + max(
                frames["main"][1],
                path["main","deep"] + frames["deep"][1],
                path["main","light"] + frames["light"][1],
            ))
            assert int(info["direct_graph_upper_bytes"]) == peak
            if target == "windows-x86_64":
                assert "win32-boundary" in reasons and info["total_upper_bytes"] == "unknown"
            else:
                assert not reasons and int(info["total_upper_bytes"]) == peak

            mixed_info, _, _, _ = read_report(cc(
                mixed, target, "--stack=1MiB", "--stack-report", "--no-opt").stdout)
            assert int(mixed_info["direct_graph_upper_bytes"]) > 2*MIB
            assert int(mixed_info["proven_minimum_bytes"]) < MIB
            # A conditional large frame isn't proof every invocation needs it.
            # Never execute this fixture under the insufficient reserve.
            boundary_info, boundary_frames, _, boundary_reasons = read_report(
                cc(boundary, target, "--stack-report", "--no-opt").stdout)
            fixed, local = boundary_frames["main"]
            if target == "windows-x86_64":
                assert boundary_info["total_upper_bytes"] == "unknown"
                assert "win32-boundary" in boundary_reasons
                # Caller's 32-byte shadow + return, then WriteFile wrapper's
                # saved rbp, fixed 80-byte area, and return into Win32.
                assert local - fixed == 32 + 8 + 8 + 80 + 8
            else:
                assert boundary_info["total_upper_bytes"] != "unknown" and local == fixed

            rec_info, _, _, rec_reasons = read_report(cc(recursive, target, "--stack-report", "--no-opt").stdout)
            assert "recursion" in rec_reasons and rec_info["direct_graph_upper_bytes"] == "unknown"
            assert rec_info["total_upper_bytes"] == "unknown" and int(rec_info["proven_minimum_bytes"]) > 0
            refused = cc(wide, target, "--stack=1MiB", "--no-opt", code=1)
            assert not refused.stdout and b"unconditional entry path requires at least" in refused.stderr
            allowed = cc(wide, target, "--stack=3MiB", "--stack-report", "--no-opt").stdout
            assert int(read_report(allowed)[0]["proven_minimum_bytes"]) > 2*MIB

            for opts in (("--opt", "--no-inline"),
                         ("--opt", "--no-inline", "--no-regalloc")):
                opt_info, opt_frames, _, _ = read_report(
                    cc(branch, target, *opts, "--stack-report").stdout)
                assert opt_info["optimized"] == "1"
                # Independent fixture check: inspect the finalized emitted
                # prologue; accounting itself does not parse assembly.
                cas = cc(branch, target, *opts).stdout
                if target == "macos-aarch64":
                    m = re.search(rb"(?m)^cfn_main:\n    stp x29, x30, \[sp, #-16\]!\n"
                                  rb"    mov x29, sp\n(?:    sub sp, sp, #(\d+)\n)?", cas)
                    save = 16
                else:
                    m = re.search(rb"(?m)^main:\n    push rbp\n    mov rbp, rsp\n"
                                  rb"(?:    sub rsp, (\d+)\n)?", cas)
                    save = 8
                assert m and opt_frames["main"][0] == save + int(m[1] or 0)
            print(f"Frame model {target}: finite branch max {peak} bytes; recursive unknown; "
                  "optimized frame and hard budget verified", flush=True)

        execute(wide, host, "--stack=3MiB")
        execute(recursive, host)
        if host != "windows-x86_64":
            public = [sys.executable, "bin/zincar"]
            report = run(public + ["stack-report", str(wide), "--raw", "--stack=3MiB"]).stdout
            assert read_report(report)[0]["explicit_budget"] == "1"
            out = work / "public"
            run(public + ["build", str(wide), "--raw", "--stack=3MiB", "-o", str(out)])
            previous = out.read_bytes()
            refused = run(public + ["build", str(wide), "--raw", "--stack=1MiB", "-o", str(out)], 1)
            assert b"explicit native stack budget" in refused.stderr and out.read_bytes() == previous
            run([str(out.resolve())], 42)
            print("Frame model public CLI: report and rejected rebuild preserve prior executable", flush=True)


if __name__ == "__main__":
    try:
        host, compiler, assembler = sys.argv[1:]
        verify(host, Path(compiler).resolve(), Path(assembler).resolve())
    except (AssertionError, OSError, subprocess.TimeoutExpired, ValueError, KeyError) as exc:
        raise SystemExit(f"Native stack verification failed: {exc}") from exc
