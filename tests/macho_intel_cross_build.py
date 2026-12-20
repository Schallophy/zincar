"""Build Intel Mach-O with the public CLI on Linux x86-64 or macOS arm64.

Verify the same transferred images separately on native Intel macOS. An
explicit Rosetta flag is available only for supplementary local/CI smoke.
"""
import argparse
from pathlib import Path
import platform
import runpy
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
TARGET = "--target=macos-x86_64"
IMAGE_CASES = {
    "argv": "tests/fixtures/macho-intel/argv.zcr",
    "stdio": "tests/fixtures/stdio-first.zcr",
    "time": "tests/fixtures/time.zcr",
}

def build(directory):
    host = (platform.system(), platform.machine())
    if host not in {("Linux", "x86_64"), ("Darwin", "arm64")}:
        raise SystemExit("cross-build requires Linux x86-64 or macOS arm64")
    gate = runpy.run_path(str(ROOT / "tests/macho_intel_gate.py"))
    directory.mkdir(parents=True, exist_ok=True)
    for name, fixture in IMAGE_CASES.items():
        args = [sys.executable, "-I", "-B", ROOT / "bin/zincar", "build",
                fixture, TARGET, "--safe", "--opt"]
        out = directory / name
        p = subprocess.run([*args, "-o", out], cwd=ROOT, capture_output=True, timeout=600)
        assert (p.returncode, p.stdout, p.stderr) == (0, b"", b""), p
        gate["assert_static_image"](out.read_bytes())

    # Exercise the other public output form as well. This must be executable
    # bytes only, and identical to the named output for the same inputs.
    p = subprocess.run([sys.executable, "-I", "-B", ROOT / "bin/zincar",
                        "build", IMAGE_CASES["argv"], TARGET, "--safe", "--opt",
                        "-o", "-"], cwd=ROOT, capture_output=True, timeout=90)
    assert (p.returncode, p.stdout, p.stderr) == (0, (directory / "argv").read_bytes(), b""), p
    print(f"Intel cross-build PASS: {host[0]}/{host[1]} produced signed x86-64 Mach-O images",
          flush=True)


def verify(directory, rosetta):
    gate = runpy.run_path(str(ROOT / "tests/macho_intel_gate.py"))
    native = gate["native_intel"]()
    if not native and not (rosetta and platform.system() == "Darwin"):
        raise SystemExit("execution acceptance requires untranslated Intel macOS")
    for name in IMAGE_CASES:
        image = directory / name
        gate["assert_static_image"](image.read_bytes())
        # Artifact transport does not preserve file permissions.
        image.chmod(0o755)
        subprocess.run(["/usr/bin/codesign", "--verify", image], check=True, timeout=15)

    p = subprocess.run([directory / "argv", "A"], cwd=directory, env={},
                       capture_output=True, timeout=15)
    assert (p.returncode, p.stdout, p.stderr) == (42, b"arg\n", b""), p
    for data in (b"", b"a\0b\xff"):
        p = subprocess.run([directory / "stdio"], cwd=directory, env={}, input=data,
                           capture_output=True, timeout=15)
        expected = data + b"|ok\n\n" + "\u8bcd😀\n\n\u8bcd😀\n\n".encode()
        assert (p.returncode, p.stdout, p.stderr) == (0, expected, b"note\n"), p
    runpy.run_path(str(ROOT / "tests/time.py"))["exercise"](directory / "time", directory, env={})
    label = "untranslated Intel" if native else "Rosetta smoke, not native acceptance"
    print(f"Intel cross-build execution PASS ({label}): {directory.name}", flush=True)


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    sub = p.add_subparsers(dest="phase", required=True)
    sub.add_parser("build").add_argument("directory", type=Path)
    execution = sub.add_parser("verify")
    execution.add_argument("directory", type=Path)
    execution.add_argument("--rosetta-smoke", action="store_true")
    args = p.parse_args()
    if args.phase == "build":
        build(args.directory.resolve())
    else:
        verify(args.directory.resolve(), args.rosetta_smoke)
