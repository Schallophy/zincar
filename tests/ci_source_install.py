"""Shared cold / clean-installed phases; never depend on another job's tools."""
import argparse
import os
from pathlib import Path
import runpy
import subprocess
import sys
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
PY = [sys.executable, "-I", "-B"]


def measure(label, fn, *args, **kwargs):
    start = perf_counter()
    value = fn(*args, **kwargs)
    if os.environ.get("ZINCAR_CI_INTEL_MEASURE") == "1":
        print(f"INTEL CI phase={label} seconds={perf_counter()-start:.3f}", flush=True)
    return value


def run(*args, env=None):
    subprocess.run([*PY, *args], cwd=ROOT, env=env, check=True)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("cold", "installed", "verify"))
    parser.add_argument("target", choices=("linux-x86_64", "macos-aarch64",
                                           "macos-x86_64", "windows-x86_64"))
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
    if cache.exists():
        raise SystemExit(f"CI {args.phase} requires a clean source checkout without {cache.name}/")

    if args.phase == "verify":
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
        run("tests/jit.py", "--with-core")
    else:
        measure("installed-source-bootstrap-and-publication", run,
                "tools/bootstrap.py", "--install")
        compiler = cache / "zincar1"
        assembler = cache / "zincar-as"
        if host == "linux-x86_64":
            # Prove first-run write denial before native core prepares caches.
            run("tests/jit_linux.py", "--installed-root", str(ROOT))
        elif host == "macos-x86_64":
            compiler = cache / "zincar1.macos"
            assembler = cache / "zincar-as.macos"
            measure("installed-native-jit", run,
                    "tests/jit_macos_intel.py", "--installed-root", str(ROOT))
        else:
            raise RuntimeError(f"unhandled install target: {host}")
        assembler_stdin = runpy.run_path(str(ROOT / "tests/assembler_stdin.py"))
        measure("installed-assembler-stdin", assembler_stdin["exercise"], assembler, cwd=ROOT)
        core = runpy.run_path(str(ROOT / "tests/core_acceptance.py"))
        measure("installed-core", core["run_core"], ROOT, [ROOT / "bin/zincar"], compiler=compiler)


if __name__ == "__main__":
    main()
