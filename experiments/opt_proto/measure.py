#!/usr/bin/env python3.12
"""A/B timing for experiments/opt_proto/opt.zcr (measurement only).

This is NOT compiler code. It builds two executables per bench case with the
current bootstrap toolchain:
  base: .zcr -> zincar1 --emit=ir -> zincar-be -> zincar-as
  opt : .zcr -> zincar1 --emit=ir -> opt.zcr -> zincar-be -> zincar-as
and checks stdout/exit code first, then times user+sys CPU alternating rounds.
"""
from __future__ import annotations

import argparse
import resource
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
BENCH = ROOT / "experiments" / "bench"

def run(cmd, **kw):
    if "stdout" not in kw:
        kw["capture_output"] = True
    return subprocess.run(cmd, **kw)


def build(target):
    boot = ROOT / ".build" / "bootstrap" / target
    zincar1, zincar_as = boot / "zincar1", boot / "zincar-as"
    if not (zincar1.is_file() and zincar_as.is_file()):
        sys.exit(f"missing bootstrap tools in {boot}")
    tmp = Path(tempfile.mkdtemp(prefix="opt-proto-"))
    be = tmp / "zincar-be"
    s = tmp / "be.s"
    r = run([str(zincar1), str(ROOT / "compiler" / "asmprint.zcr"),
             f"--target={target}",
             f"--module-source={ROOT / 'compiler' / 'stack_model.zcr'}",
             f"--module-source={ROOT / 'compiler' / 'stack.zcr'}"], stdout=s.open("wb"))
    if r.returncode:
        sys.exit(f"zincar-be build failed: {r.stderr.decode()}")
    r = run([str(zincar_as), str(s), f"--target={target}"], stdout=be.open("wb"))
    if r.returncode:
        sys.exit(f"zincar-be assemble failed: {r.stderr.decode()}")
    be.chmod(0o755)
    # The prototype pass itself is a zincar program; it must build with zincar1.
    opt = tmp / "zincar-opt"
    s = tmp / "opt.s"
    r = run([str(zincar1), str(ROOT / "experiments" / "opt_proto" / "opt.zcr"),
             f"--target={target}"], stdout=s.open("wb"))
    if r.returncode:
        sys.exit(f"zincar-opt build failed: {r.stderr.decode()}")
    r = run([str(zincar_as), str(s), f"--target={target}"], stdout=opt.open("wb"))
    if r.returncode:
        sys.exit(f"zincar-opt assemble failed: {r.stderr.decode()}")
    opt.chmod(0o755)
    return tmp, zincar1, zincar_as, be, opt


def compile_exe(tmp, zincar1, zincar_as, be, opt_tool, src, name, opt, target):
    ir = tmp / f"{name}{'.opt' if opt else ''}.ir"
    r = run([str(zincar1), str(src), "--emit=ir"], stdout=ir.open("wb"))
    if r.returncode:
        sys.exit(f"{name}: zincar1 --emit=ir failed: {r.stderr.decode()}")
    if opt:
        r = run([str(opt_tool), str(ir)], stdout=(tmp / f"{name}.opt2.ir").open("wb"))
        if r.returncode:
            sys.exit(f"{name}: opt failed: {r.stderr.decode()}")
        ir = tmp / f"{name}.opt2.ir"
    cas = tmp / f"{name}{'.opt' if opt else ''}.cas"
    exe = tmp / f"{name}{'.opt' if opt else ''}"
    r = run([str(be), str(ir), f"--target={target}"], stdout=cas.open("wb"))
    if r.returncode:
        sys.exit(f"{name}: zincar-be failed: {r.stderr.decode()}")
    r = run([str(zincar_as), str(cas), f"--target={target}"], stdout=exe.open("wb"))
    if r.returncode:
        sys.exit(f"{name}: zincar-as failed: {r.stderr.decode()}")
    exe.chmod(0o755)
    return exe


def child_cpu():
    r = resource.getrusage(resource.RUSAGE_CHILDREN)
    return r.ru_utime + r.ru_stime


def measure(exe, timeout):
    c0 = child_cpu()
    subprocess.run([str(exe)], stdout=subprocess.DEVNULL,
                   stderr=subprocess.DEVNULL, timeout=timeout, check=True)
    return (child_cpu() - c0) * 1e3


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default="macos-aarch64")
    ap.add_argument("--rounds", type=int, default=9)
    ap.add_argument("--cases", default="", help="comma-separated subset (default: all)")
    args = ap.parse_args()

    tmp, zincar1, zincar_as, be, opt_tool = build(args.target)
    names = sorted(p.stem for p in BENCH.glob("*.zcr"))
    if args.cases:
        names = [n for n in names if n in set(args.cases.split(","))]
    rows = []
    for name in names:
        src = BENCH / f"{name}.zcr"
        base = compile_exe(tmp, zincar1, zincar_as, be, opt_tool, src, name, False, args.target)
        opt = compile_exe(tmp, zincar1, zincar_as, be, opt_tool, src, name, True, args.target)
        a = run([str(base)])
        b = run([str(opt)])
        if (a.stdout, a.returncode) != (b.stdout, b.returncode):
            print(f"FAIL {name}: pass changed behavior", file=sys.stderr)
            print(f"  base exit={a.returncode} out={a.stdout!r}", file=sys.stderr)
            print(f"  opt  exit={b.returncode} out={b.stdout!r}", file=sys.stderr)
            return 1
        measure(base, 20); measure(opt, 20)
        tb, to = [], []
        for rnd in range(args.rounds):
            order = [(base, tb), (opt, to)] if rnd % 2 == 0 else [(opt, to), (base, tb)]
            for exe, store in order:
                store.append(measure(exe, 20))
        rows.append((name, statistics.median(tb), statistics.median(to)))

    print(f"{'case':10s} {'base ms':>9s} {'pass ms':>9s} {'delta':>8s}")
    print(f"{'-'*10} {'-'*9} {'-'*9} {'-'*8}")
    for name, b, o in rows:
        print(f"{name:10s} {b:9.2f} {o:9.2f} {100*(o-b)/b:+7.1f}%")
    return 0


if __name__ == "__main__":
    sys.exit(main())
