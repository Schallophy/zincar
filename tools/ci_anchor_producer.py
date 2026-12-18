"""Publish an independently verified predecessor on the upstream main runner."""
import argparse
import hashlib
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
PY = [sys.executable, "-I", "-B"]
REV = re.compile(r"[0-9a-f]{40}")
NUMBER = re.compile(r"[1-9][0-9]*")


def verify_producer_context(env, actual_head):
    if (env.get("GITHUB_ACTIONS") != "true"
            or env.get("GITHUB_REPOSITORY_ID") != "1500105818"
            or env.get("GITHUB_REF") != "refs/heads/main"
            or env.get("GITHUB_EVENT_NAME") not in ("push", "workflow_dispatch")
            or env.get("GITHUB_SHA") != actual_head or not REV.fullmatch(actual_head)
            or not NUMBER.fullmatch(env.get("GITHUB_RUN_ID", ""))
            or not NUMBER.fullmatch(env.get("GITHUB_RUN_ATTEMPT", ""))):
        raise ValueError("frozen-anchor publication requires an exact upstream main run")


def produce(target):
    proof = runpy.run_path(str(ROOT / "tools/anchor_artifact.py"))
    if proof["BOOT"]["host_target"]() != target:
        raise ValueError(f"wrong producer architecture for {target}")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True).strip()
    verify_producer_context(os.environ, head)
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT):
        raise ValueError("producer checkout is not clean")
    root = Path(os.environ["RUNNER_TEMP"]).resolve(strict=True)
    if ROOT == root or ROOT in root.parents:
        raise ValueError("producer output must be outside the checkout")
    parent = Path(tempfile.mkdtemp(prefix="zincar-anchor-publication-", dir=root))
    artifact = parent / "frozen"
    command = [*PY, "tools/anchor_artifact.py"]
    subprocess.run([*command, "produce", str(artifact)], cwd=ROOT, check=True)
    pin = hashlib.sha256((artifact / "manifest.json").read_bytes()).hexdigest()
    # This production proof uses the actual frozen host pair and an independent
    # source-only cold build. Only the predecessor, not current tools, is uploaded.
    subprocess.run([*command, "verify", str(artifact), "--manifest-sha256", pin,
                    "--compare-cold"], cwd=ROOT, check=True)
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as stream:
        print(f"directory={artifact}", file=stream)
        print(f"manifest_sha256={pin}", file=stream)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("target")
    produce(parser.parse_args().target)
