"""Shared cold / clean-installed phases; never depend on another job's tools."""
import argparse
import os
from pathlib import Path
import runpy
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
PY = [sys.executable, "-I", "-B"]


def run(*args, env=None):
    subprocess.run([*PY, *args], cwd=ROOT, env=env, check=True)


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
    parser.add_argument("phase", choices=("cold", "installed", "verify", "accept"))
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
    if args.phase != "accept" and cache.exists():
        raise SystemExit(f"CI {args.phase} requires a clean source checkout without {cache.name}/")

    if args.phase == "verify":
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
