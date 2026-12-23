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


def cold_cli_fixture(target, pair, parent):
    """Exercise a real empty-cache build using the independently source-built pair."""
    if os.path.lexists(ROOT / ".build"):
        raise ValueError("cold CLI acceptance requires an empty checkout")
    compiler, assembler = pair / "zincar1", pair / "zincar-as"
    suite = parent / "cold-build-suite"
    cas = parent / "cold-build-suite.cas"
    tag = "--target=" + target
    with cas.open("wb") as output:
        subprocess.run([compiler, "tests/build.zcr", tag, "--stack=compiler"],
                       cwd=ROOT, stdout=output, check=True)
    with suite.open("wb") as output:
        subprocess.run([assembler, cas, tag], cwd=ROOT, stdout=output, check=True)
    suite.chmod(0o700)
    scratch = parent / "cold-build-scratch"
    scratch.mkdir()
    result = subprocess.run([suite, pair, scratch, target, os.environ.get("PATH", ""),
                             sys.executable, "cold-only"], cwd=ROOT,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=600)
    log = result.stdout.decode("utf-8", errors="replace")
    print(log, end="", flush=True)
    passed = re.findall(r"^build cold PASS \(([0-9]+) items\)$", log, re.MULTILINE)
    if result.returncode != 0 or len(passed) != 1 or int(passed[0]) < 4:
        raise ValueError("independent empty-checkout CLI build proof failed")
    print("NATIVE PREDECESSOR: genuine cold CLI build, output parity and execution verified")


def produce_native(proof, target, head, parent, artifact):
    """Publish a source-root pair only after independent reconstruction and live gates."""
    if os.path.lexists(ROOT / ".build"):
        raise ValueError("native predecessor producer requires a clean tool cache")
    pair = parent / "native-pair"
    windows = target == "windows-x86_64"
    if windows:
        entry = ["pwsh", "-NoProfile", "-File", str(ROOT / "tools/bootstrap.ps1"), "-Toolchain"]
        names = ("zincar1.exe", "zincar-as.exe")
    else:
        entry = ["sh", str(ROOT / "tools/bootstrap.sh"), "--toolchain"]
        names = ("zincar1", "zincar-as")
    subprocess.run([*entry, str(pair)], cwd=ROOT, check=True)
    compiler, assembler = (pair / name for name in names)
    # Compare a second source-only replay, never a preinstalled compiler.
    if windows:
        second = parent / "independent-pair"
        subprocess.run([*entry, str(second)], cwd=ROOT, check=True)
        for name in names:
            if (pair / name).read_bytes() != (second / name).read_bytes():
                raise ValueError("independent Windows root tools disagree")
        proof["BOOT"]["publish_windows"](ROOT / ".build/windows-x86_64",
                                          compiler.read_bytes(), assembler.read_bytes())
    else:
        # The genuine cold-only CLI fixture performs the second independent
        # reconstruction and proves the public build entry, not just rebootstrap.
        cold_cli_fixture(target, pair, parent)
        for name in names:
            if (pair / name).read_bytes() != (ROOT / ".build/test" / name).read_bytes():
                raise ValueError("independent POSIX root tools disagree")
    if windows:
        for gate in proof["GATES"]:
            subprocess.run([*PY, "tools/" + gate, target, str(compiler), str(assembler)],
                           cwd=ROOT, check=True)
    else:
        proof["native_posix_gates"](ROOT, target, compiler, assembler)
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=ROOT):
        raise ValueError("native predecessor source changed during proof")
    source_manifest = proof["read_regular"](pair / "SOURCE_SHA256SUMS", proof["MAX_MANIFEST"])
    identity = proof["native_identity"](ROOT, target, head, source_manifest)
    artifact.mkdir()
    payload = dict(zip(proof["native_names"](target), (
        proof["read_regular"](compiler, proof["MAX_TOOL"]),
        proof["read_regular"](assembler, proof["MAX_TOOL"]), source_manifest)))
    for name, data in payload.items():
        (artifact / name).write_bytes(data)
    raw = proof["json_bytes"]({**identity, "tools": {
        name: proof["sha"](data) for name, data in payload.items()}})
    (artifact / "manifest.json").write_bytes(raw)
    pin = proof["sha"](raw)
    if proof["metadata"](artifact, target, identity, pin) != payload:
        raise ValueError("native predecessor publication did not preserve verified bytes")
    print("NATIVE PREDECESSOR PASS: independent source roots, exact pair and current policy gates")
    return pin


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
    if not os.path.lexists(ROOT / "bootstrap.lock"):
        pin = produce_native(proof, target, head, parent, artifact)
    else:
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
