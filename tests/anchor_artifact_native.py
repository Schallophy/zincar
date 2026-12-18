"""Opt-in native proof: compare ephemeral frozen tools to a separate cold build.

This is a validation recipe, not a trusted producer or publishing mechanism.
Run it only in the existing host lane on affected revisions or a manual pilot.
"""
import argparse
import hashlib
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
PY = [sys.executable, "-I", "-B"]
HOSTS = ("linux-x86_64", "macos-aarch64", "macos-x86_64", "windows-x86_64")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target", choices=HOSTS)
    args = parser.parse_args()
    native = runpy.run_path(str(ROOT / "tools/bootstrap.py"))["host_target"]()
    if args.target != native:
        raise SystemExit(f"native anchor proof requires {args.target}, got {native!r}")

    subprocess.run([*PY, "tests/anchor_artifact.py"], cwd=ROOT, check=True)
    with tempfile.TemporaryDirectory(prefix="zincar-anchor-proof-") as tmp:
        artifact = Path(tmp).resolve() / "proof-only-anchor"
        current = artifact.parent / "current-pair"
        command = [*PY, "tools/anchor_artifact.py"]
        start = perf_counter()
        subprocess.run([*command, "produce", artifact], cwd=ROOT, check=True)
        print(f"Pilot local producer: {perf_counter() - start:.3f} s", flush=True)
        # Local same-worker proof only. Production verifier pins must instead
        # come from protected, independent configuration, never an artifact.
        pin = hashlib.sha256((artifact / "manifest.json").read_bytes()).hexdigest()
        start = perf_counter()
        subprocess.run([*command, "verify", artifact, "--manifest-sha256", pin,
                        "--compare-cold", "--result", current], cwd=ROOT, check=True)
        if {item.name for item in current.iterdir()} != {"compiler", "assembler"}:
            raise SystemExit("missing verified current tools")
        print(f"Pilot verification plus independent cold: {perf_counter() - start:.3f} s", flush=True)
    print("ANCHOR NATIVE PILOT PASS: scratch deleted; no publication", flush=True)


if __name__ == "__main__":
    main()
