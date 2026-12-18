"""Run native POSIX tests with a current pair rebuilt from a pinned predecessor.

The caller supplies independent archive and manifest pins from trusted main.
No PR-generated current tool, receipt, or cache is ever used as a predecessor.
"""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
FROZEN = runpy.run_path(str(ROOT / "tools/anchor_artifact.py"))
BUNDLE = runpy.run_path(str(ROOT / "tools/ci_anchor_bundle.py"))
PY = [sys.executable, "-I", "-B"]
SUFFIX = {"linux-x86_64": "", "macos-x86_64": ".macos", "macos-aarch64": ".aarch64"}


def revision(root):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


def check_checkout(root, expected):
    if revision(root) != expected or os.path.lexists(root / ".build"):
        raise ValueError("fast CI needs an exact checkout before any build")
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=root):
        raise ValueError("fast CI requires clean staged source")


def names(target):
    tail = SUFFIX[target]
    seed = (f"seed1.{target}", f"seed-as.{target}")
    live = ("zincar1" + tail, "zincar1.base" + tail, "zincar-as" + tail)
    strict = ("test/zincar1", "test/zincar-as", "test/zincar-be")
    return seed + live + strict, tuple(name + ".origin" for name in live + strict)


def read_prepared(cache, target):
    binaries, origins = names(target)
    data = {name: FROZEN["read_regular"](cache / name, FROZEN["MAX_TOOL"])
            for name in binaries}
    data.update({name: FROZEN["read_regular"](cache / name, 256) for name in origins})
    return data


def materialize(root, target, payload):
    binaries, _ = names(target)
    dest = root / ".build"
    if os.path.lexists(dest):
        raise ValueError("fast CI destination is not clean")
    with tempfile.TemporaryDirectory(prefix=".ci-prep-", dir=root) as tmp:
        stage = Path(tmp) / "prepared"
        stage.mkdir(mode=0o700)
        for name, data in payload.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o700 if name in binaries else 0o600)
        stage.rename(dest)


def baseline_inputs(args, target):
    names = FROZEN["tool_names"](target)
    image = BUNDLE["read_archive"](args.archive, args.archive_sha256, names)
    with tempfile.TemporaryDirectory(prefix="zincar-frozen-fetch-") as t:
        folder = Path(t).resolve() / "frozen"
        BUNDLE["stage"](image, folder)
        with tempfile.TemporaryDirectory(prefix="zincar-cold-") as d:
            work = Path(d).resolve()
            recipe = FROZEN["stage"](work, target, args.strict_root)
            verified = FROZEN["metadata"](folder, target, recipe, args.manifest_sha256)
            cache, _ = FROZEN["bundle_dir"](work, target)
            cache.mkdir(mode=0o700)
            for file, data in verified.items():
                out = cache / file
                out.write_bytes(data)
                out.chmod(0o700)
            FROZEN["invoke_worker"](work, target, "verify-current")
            # Verify the current checkout's tool generation, convergence,
            # former limits, and policy gates before moving current tools.
            receipts = read_prepared(work / ".build", target)
            current = work / "current-receipt"
            for cached, role in (("test/zincar1", "compiler"), ("test/zincar-as", "assembler")):
                if receipts[cached] != FROZEN["read_regular"](current / role, FROZEN["MAX_TOOL"]):
                    raise ValueError("fast proof and current prepared pair disagree")
            return receipts


def snapshot(root, target):
    d = root / ".build"
    if (d / "anchor").exists():
        raise ValueError("fast native test unexpectedly replayed frozen anchors")
    return {k: hashlib.sha256(v).hexdigest() for k, v in read_prepared(d, target).items()}


def strict(root, target, payload, jobs):
    materialize(root, target, payload)
    before = snapshot(root, target)
    subprocess.run([*PY, str(root / "bin/zincar"), "test",
                    "-j", str(jobs), "--strict"], cwd=root, check=True)
    if before != snapshot(root, target):
        raise ValueError("strict tests rebuilt or changed a prepared current tool")


def installed(root, target, payload):
    materialize(root, target, payload)
    stage = root / ".build"
    FROZEN["BOOT"]["publish_posix_install"](root, target, stage / "test/zincar1",
                                           stage / "test/zincar-as")
    before = snapshot(root, target)
    tests = runpy.run_path(str(root / "tests/ci_source_install.py"))
    tests["posix_installed"](target)
    if before != snapshot(root, target):
        raise ValueError("native install tests rebuilt or changed a prepared current tool")


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", required=True, type=Path)
    p.add_argument("--archive-sha256", required=True)
    p.add_argument("--manifest-sha256", required=True)
    p.add_argument("--strict-root", required=True, type=Path)
    p.add_argument("--installed-root", type=Path)
    p.add_argument("--jobs", type=int, default=4)
    args = p.parse_args()
    target = FROZEN["BOOT"]["host_target"]()
    if target not in SUFFIX:
        raise ValueError("fast proof requires a supported native POSIX host")
    if target == "macos-x86_64":
        native = runpy.run_path(str(ROOT / "tests/macho_intel_gate.py"))["native_intel"]
        if not native():
            raise ValueError("Intel fast proof is not valid under Rosetta")
    args.strict_root = args.strict_root.resolve(strict=True)
    expected = revision(ROOT)
    if os.environ.get("GITHUB_ACTIONS") == "true" and expected != os.environ["GITHUB_SHA"]:
        raise ValueError("fast proof must run on the exact selected merge revision")
    check_checkout(args.strict_root, expected)
    if args.installed_root is not None:
        args.installed_root = args.installed_root.resolve(strict=True)
        if args.installed_root == args.strict_root or target == "macos-aarch64":
            raise ValueError("installation proof needs an independent Linux or Intel checkout")
        check_checkout(args.installed_root, expected)
    start = perf_counter()
    payload = baseline_inputs(args, target)
    print(f"FAST DAILY: rebuilt and verified current tools once ({perf_counter()-start:.3f}s)", flush=True)
    strict(args.strict_root, target, payload, args.jobs)
    if args.installed_root is not None:
        installed(args.installed_root, target, payload)
    print(f"FAST DAILY: {target}; current tools unchanged ({perf_counter()-start:.3f}s)", flush=True)


if __name__ == "__main__":
    main()
