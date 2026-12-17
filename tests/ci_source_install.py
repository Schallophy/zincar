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


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("phase", choices=("cold", "installed"))
    parser.add_argument("target", choices=("linux-x86_64", "macos-aarch64", "windows-x86_64"))
    args = parser.parse_args()

    host = runpy.run_path(str(ROOT / "tools/bootstrap.py"))["host_target"]()
    if host != args.target:
        raise SystemExit(f"CI expected native {args.target}, got {host!r}")
    cache = ROOT / ".build"
    if cache.exists():
        raise SystemExit(f"CI {args.phase} requires a clean source checkout without {cache.name}/")

    if args.phase == "cold":
        run("tools/bootstrap.py", "--cold")
        if cache.exists():
            raise SystemExit("source-only cold bootstrap unexpectedly produced checkout-local tools")
        return

    if host == "windows-x86_64":
        # Includes independent text-only staging, actual native cmd.exe and
        # core acceptance, generation publication, rollback and hosted C ABI.
        run("tests/windows_install.py", env={**os.environ, "ZINCAR_TEST_COFF": "1"})
    elif host == "macos-aarch64":
        # Reuse one fresh, relocated install for the shared core and all
        # original Apple JIT runner/sandbox tests.
        run("tests/jit.py", "--with-core")
    else:
        run("tools/bootstrap.py", "--install")
        # Reuse the source installation and prove first-run write denial
        # before any native core command prepares build cache artifacts.
        run("tests/jit_linux.py", "--installed-root", str(ROOT))
        assembler_stdin = runpy.run_path(str(ROOT / "tests/assembler_stdin.py"))
        assembler_stdin["exercise"](cache / "zincar-as", cwd=ROOT)
        core = runpy.run_path(str(ROOT / "tests/core_acceptance.py"))
        core["run_core"](ROOT, [ROOT / "bin/zincar"], compiler=cache / "zincar1")

    if host == "windows-x86_64":
        print(f"JIT contract: native port not yet enabled for {host}; native core/CLI executed",
              flush=True)


if __name__ == "__main__":
    main()
