"""Shared cold / clean-installed phases; never depend on another job's tools."""
import argparse
import os
from pathlib import Path
import runpy
import signal
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PY = [sys.executable, "-I", "-B"]


def run(*args, env=None):
    subprocess.run([*PY, *args], cwd=ROOT, env=env, check=True)


def independent_roots(roots):
    roots = [root.resolve(strict=True) for root in roots]
    for i, root in enumerate(roots):
        if any(root == other or root in other.parents or other in root.parents
               for other in roots[:i]):
            raise ValueError("cold acceptance requires separate checkouts")
    return roots


def parallel_cold(host, sha, installed, strict, cold312, py39, py312):
    """Keep all native cold proofs independent while overlapping their work."""
    if host == "windows-x86_64" or not (sha and installed and strict):
        raise ValueError("parallel cold acceptance requires a native POSIX target and exact checkouts")
    linux = host == "linux-x86_64"
    if linux != bool(cold312 or py39 or py312) or (linux and not all((cold312, py39, py312))):
        raise ValueError("Linux cold acceptance requires both pinned Python lanes")
    roots = independent_roots([ROOT, installed, strict] + ([cold312] if linux else []))
    harness = runpy.run_path(str(ROOT / "tests/ci_linux_phases.py"))
    for root in roots:
        harness["validate_checkout"](root, sha)
        if os.path.lexists(root / "bootstrap.lock"):
            raise ValueError("parallel cold acceptance requires the native source root")

    def cancelled(signum, frame):
        raise KeyboardInterrupt(f"cancelled ({signum})")

    signal.signal(signal.SIGTERM, cancelled)
    with tempfile.TemporaryDirectory(prefix="zincar-posix-cold-") as directory:
        cold_commands, acceptance_commands, deadlines = {}, {}, {}
        receipts = None
        if linux:
            # Use both original cold workers directly so a failure or
            # cancellation cannot leave a nested process-group supervisor.
            cold_commands, receipts, native = harness["prepare_lanes"](
                sha, roots[0], roots[3], py39, py312, directory)
            if not native:
                raise ValueError("expected independent native cold workers")
            deadlines = {name: 300 for name in cold_commands}

        def add(commands, name, root, phase):
            scratch = Path(directory) / f"{name}-tmp"
            scratch.mkdir()
            env = dict(os.environ)
            env.update({key: str(scratch) for key in ("TMPDIR", "TEMP", "TMP")})
            commands[name] = ([*PY, "tests/ci_source_install.py", phase, host], root,
                              env, Path(directory) / f"{name}.log")

        if not linux:
            add(cold_commands, "cold", roots[0], "cold")
        add(acceptance_commands, "installed", roots[1], "installed")
        add(acceptance_commands, "strict", roots[2], "strict")
        try:
            # Preserve the independent cold-pair/zscan deadline on small
            # runners. Overlap the two acceptance lanes after the cold proof
            # finishes instead of competing with four simultaneous builds.
            cold_elapsed = harness["supervise"](cold_commands, parallel=True, timeout=1800,
                                                lane_timeouts=deadlines)
            if receipts is not None:
                harness["compare_pairs"](receipts[9], receipts[12], both_native=True)
            print(f"POSIX independent cold proof passed ({cold_elapsed:.3f}s)", flush=True)
            acceptance_elapsed = harness["supervise"](acceptance_commands, parallel=True, timeout=1800)
            for root in roots:
                actual = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
                status = subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=root)
                if actual != sha or status:
                    raise ValueError(f"cold acceptance changed the source checkout: {root}")
        finally:
            harness["print_logs"]({**cold_commands, **acceptance_commands})
        print(f"POSIX COLD PHASES PASS: {cold_elapsed + acceptance_elapsed:.3f} s total", flush=True)


def posix_installed(host, *, prepared=False):
    cache = ROOT / ".build"
    compiler = cache / "zincar1"
    assembler = cache / "zincar-as"
    if host == "linux-x86_64":
        # Prove first-run write denial before native core prepares caches.
        args = ["tests/jit_linux.py", "--installed-root", str(ROOT)]
        if prepared:
            args.append("--reuse-verified-driver")
        run(*args)
    elif host == "macos-x86_64":
        compiler = cache / "zincar1.macos"
        assembler = cache / "zincar-as.macos"
        run("tests/jit_macos_intel.py", "--installed-root", str(ROOT))
        launcher = runpy.run_path(str(ROOT / "bin/zincar"))
        driver, status, detail = launcher["validate_native_driver"](ROOT, cache, host)
        if status != "ok" or driver is None:
            raise AssertionError(f"Intel native build driver installation {status}: {detail}")
        print("Intel native build driver installation: validated", flush=True)
    else:
        raise RuntimeError(f"unhandled install target: {host}")
    assembler_stdin = runpy.run_path(str(ROOT / "tests/assembler_stdin.py"))
    assembler_stdin["exercise"](assembler, cwd=ROOT)
    assembler_stdin["exercise_memory"](compiler, host, cwd=ROOT)
    core = runpy.run_path(str(ROOT / "tests/core_acceptance.py"))
    core["run_core"](ROOT, [ROOT / "bin/zincar"], compiler=compiler,
                     growing_ir_workers=2 if host == "macos-x86_64" else 1,
                     native_fixture_driver=host == "linux-x86_64", workers=3)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("cold", "installed", "verify", "accept", "strict", "parallel"))
    parser.add_argument("target", choices=("linux-x86_64", "macos-aarch64",
                                           "macos-x86_64", "windows-x86_64"))
    parser.add_argument("--sha")
    parser.add_argument("--installed-root", type=Path)
    parser.add_argument("--strict-root", type=Path)
    parser.add_argument("--linux-312-root", type=Path)
    parser.add_argument("--python39", type=Path)
    parser.add_argument("--python312", type=Path)
    args = parser.parse_args()

    host = runpy.run_path(str(ROOT / "tools/bootstrap.py"))["host_target"]()
    if host != args.target:
        raise SystemExit(f"CI expected native {args.target}, got {host!r}")
    if host == "macos-x86_64":
        native_intel = runpy.run_path(str(ROOT / "tests/macho_intel_gate.py"))["native_intel"]
        if not native_intel():
            raise SystemExit(f"CI {args.phase} requires untranslated Intel macOS")
    # Every CI phase checks the triggering SHA against its own checkout.
    # Do not require Git metadata for local source archives.
    if os.environ.get("GITHUB_ACTIONS") == "true":
        actual = subprocess.check_output(["git", "rev-parse", "HEAD"],
                                         cwd=ROOT, text=True).strip()
        expected = os.environ["GITHUB_SHA"]
        if actual != expected:
            raise SystemExit(f"CI {args.phase} checkout mismatch: {actual} != {expected}")
    cache = ROOT / ".build"
    if args.phase != "accept" and cache.exists():
        raise SystemExit(f"CI {args.phase} requires a clean source checkout without {cache.name}/")

    if args.phase == "verify":
        return

    if args.phase == "strict":
        subprocess.run([str(ROOT / "bin/zincar"), "test", "--trust", "-j", "4"],
                       cwd=ROOT, check=True)
        return

    if args.phase == "parallel":
        parallel_cold(host, args.sha, args.installed_root, args.strict_root,
                      args.linux_312_root, args.python39, args.python312)
        return

    if args.phase == "accept":
        if not cache.is_dir():
            raise SystemExit("CI accept requires a prepared .build/ directory")
        if host == "macos-aarch64":
            run("tests/jit.py", "--with-core", "--prepared-root", str(ROOT))
        elif host == "windows-x86_64":
            raise SystemExit("Windows fast acceptance uses tests/windows_install.py --prepared-pair")
        else:
            posix_installed(host, prepared=True)
        return

    if args.phase == "cold":
        run("tools/bootstrap.py", "--cold")
        if cache.exists():
            raise SystemExit("source-only cold bootstrap unexpectedly produced checkout-local tools")
        return

    if host == "windows-x86_64":
        # Includes independent text-only staging, actual native cmd.exe and
        # JIT/core acceptance, generation publication, rollback and hosted C ABI.
        run("tests/windows_install.py", env={**os.environ, "ZINCAR_TEST_COFF": "1"})
    elif host == "macos-aarch64":
        # Reuse one fresh, relocated install for the shared core and all
        # original Apple JIT runner/sandbox tests.
        run("tests/jit.py", "--with-core", "--retain-verified-driver")
    else:
        run("tools/bootstrap.py", "--install")
        posix_installed(host)


if __name__ == "__main__":
    main()
