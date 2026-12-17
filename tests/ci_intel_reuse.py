"""Opt-in local receipt: reuse exact-revision native Intel preparation, not checks."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
HOST = "macos-x86_64"
BOOT = runpy.run_path(str(ROOT / "tools/bootstrap.py"))
AUDIT = runpy.run_path(str(ROOT / "tools/anchor_audit.py"))
PY = [sys.executable, "-I", "-B"]
SEED = (f"seed1.{HOST}", f"seed-as.{HOST}")
RELEASE = ("zincar1.macos", "zincar1.base.macos", "zincar-as.macos")
TEST = ("test/zincar1", "test/zincar-as", "test/zincar-be")
HEX = re.compile(r"[a-f0-9]{64}")
REV = re.compile(r"[a-f0-9]{40}")
MAX_BYTES = 16 * 1024 * 1024


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def canonical(data):
    return json.dumps(data, sort_keys=True, separators=(",", ":")).encode("ascii") + b"\n"


def entries(chain):
    matched = set()
    for item in chain:
        name = item["name"]
        if not re.fullmatch(r"[0-9]{4}\.[0-9]{2}\.[0-9]{2}-[a-f0-9]{7,40}", name) or name in matched:
            raise ValueError("invalid or duplicate frozen anchor name")
        matched.add(name)
    anchors = tuple(f"anchor/{name}/{tool}" for name in sorted(matched)
                    for tool in ("zincar1", "zincar-as"))
    binaries = SEED + RELEASE + TEST + anchors
    origins = tuple(name + ".origin" for name in RELEASE + TEST)
    return binaries, origins


def metadata(root):
    def git(*args):
        return subprocess.check_output(["git", *args], cwd=root)

    head = git("rev-parse", "--verify", "HEAD").strip().decode("ascii")
    expected = os.environ.get("GITHUB_SHA", head)
    if not REV.fullmatch(head) or head != expected:
        raise ValueError("Intel trial checkout is not the exact tested revision")
    if git("status", "--porcelain", "--untracked-files=all"):
        raise ValueError("Intel trial requires a clean checkout")
    # Cold and strict have separate source trees; bind the receipt to the full
    # commit AND tree, and check the immutable inputs as normal.
    tree = git("rev-parse", "HEAD^{tree}").strip().decode("ascii")
    if not REV.fullmatch(tree):
        raise ValueError("invalid Intel trial Git tree")
    chain = AUDIT["verify"](root)
    return {"format": "intel-exact-run-prep-v1", "host": HOST, "revision": head,
            "tree": tree, "chain": chain}


def need_dir(path):
    if not stat.S_ISDIR(path.lstat().st_mode) or path.resolve(strict=True) != path:
        raise ValueError(f"non-regular Intel receipt directory: {path}")


def read_regular(path, maximum, *, executable=False):
    if path.resolve(strict=True) != path:
        raise ValueError(f"linked Intel receipt file: {path}")
    with os.fdopen(os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK), "rb") as stream:
        info = os.fstat(stream.fileno())
        if (not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= maximum
                or executable and not info.st_mode & stat.S_IXUSR):
            raise ValueError(f"invalid Intel receipt file: {path}")
        data = stream.read(maximum + 1)
    if len(data) != info.st_size:
        raise ValueError(f"Intel receipt file changed: {path}")
    return data


def contents(cache, identity):
    need_dir(cache)
    binaries, origins = entries(identity["chain"])
    raw = {name: read_regular(cache / name, MAX_BYTES, executable=True)
           for name in binaries}
    raw.update({name: read_regular(cache / name, 256) for name in origins})
    # Little-endian Mach-O 64-bit thin x86_64 executable. Running the fixtures
    # in the receiving checkout remains the native execution test.
    for name in binaries:
        data = raw[name]
        if (len(data) < 32 or data[:8] != bytes.fromhex("cffaedfe07000001")
                or data[12:16] != bytes.fromhex("02000000")):
            raise ValueError(f"wrong architecture or kind for Intel tool: {name}")
    return raw


def file_digests(raw):
    return {name: digest(payload) for name, payload in sorted(raw.items())}


def materialize(folder, raw, identity):
    binaries, _ = entries(identity["chain"])
    for name, data in raw.items():
        dst = folder / name
        dst.parent.mkdir(parents=True, exist_ok=True)
        dst.write_bytes(data)
        dst.chmod(0o700 if name in binaries else 0o600)


def publish(cache, out, identity):
    need_dir(out.parent)
    if os.path.lexists(out):
        raise ValueError("Intel receipt destination must not already exist")
    raw = contents(cache, identity)
    with tempfile.TemporaryDirectory(prefix="intel-publish-", dir=out.parent) as temp:
        stage = Path(temp) / "prepared"
        stage.mkdir(mode=0o700)
        materialize(stage, raw, identity)
        (stage / "manifest.json").write_bytes(canonical({**identity, "files": file_digests(raw)}))
        stage.rename(out)
    print(f"INTEL CI prepared tools count={len(raw)} digest={digest(canonical(file_digests(raw)))}",
          flush=True)


def receive(receipt, root, identity):
    need_dir(receipt)
    data = read_regular(receipt / "manifest.json", 128 * 1024)
    doc = json.loads(data)
    names = set().union(*entries(identity["chain"]))
    files = doc.get("files") if isinstance(doc, dict) else None
    if (canonical(doc) != data or not isinstance(files, dict)
            or doc != {**identity, "files": files} or set(files) != names
            or any(not isinstance(value, str) or not HEX.fullmatch(value)
                   for value in files.values())):
        raise ValueError("Intel receipt identity or inventory mismatch")
    visible = {item.relative_to(receipt).as_posix() for item in receipt.rglob("*")
               if item.is_symlink() or not item.is_dir()}
    if visible != names | {"manifest.json"}:
        raise ValueError("Intel receipt inventory has undeclared files")
    raw = contents(receipt, identity)
    if file_digests(raw) != files:
        raise ValueError("Intel receipt digest mismatch")
    dest = root / ".build"
    if os.path.lexists(dest):
        raise ValueError("Intel strict checkout must be cold before receipt installation")
    with tempfile.TemporaryDirectory(prefix=".ci-intel-import-", dir=root) as temp:
        stage = Path(temp) / "prepared"
        stage.mkdir(mode=0o700)
        materialize(stage, raw, identity)
        stage.rename(dest)
    return files


def phase(label, start):
    print(f"INTEL CI phase={label} seconds={perf_counter()-start:.3f}", flush=True)


def timed_strict(root, mode, receipt, identity):
    cache = root / ".build"
    before = perf_counter()
    if os.path.lexists(cache):
        raise ValueError("Intel strict checkout already has a tools cache")
    expected = receive(receipt, root, identity) if mode == "reuse" else None
    phase("strict-receipt-or-empty", before)
    before = perf_counter()
    tools = runpy.run_path(str(root / "bin/zincar"))["Tools"](HOST, "auto")
    if mode == "reuse" and any(check() for check in
                              (tools.seed_stale, tools.c1_stale, tools.asm_stale, tools.base_stale)):
        raise ValueError("transferred tools should already be fresh in strict checkout")
    def stamps():
        return {name: (item.st_ino, item.st_mtime_ns) for name in expected
                for item in ((cache / name).stat(),)}

    prior = stamps() if expected is not None else None
    tools.ensure_tools()
    tools.ensure_test_tools()
    actual = file_digests(contents(cache, identity))
    if expected is not None and (expected != actual or prior != stamps()):
        raise ValueError("strict preparation rebuilt an imported tool")
    phase("strict-tool-preparation", before)
    print(f"INTEL CI strict-preparation mode={mode} digest={digest(canonical(actual))}",
          flush=True)
    before = perf_counter()
    subprocess.run([*PY, str(root / "bin/zincar"), "test", "-j", "4", "--trust", "--strict"],
                   cwd=root, check=True)
    phase("strict-native-suite-and-independent-trust", before)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("cold", "strict"))
    parser.add_argument("mode", choices=("fresh", "reuse"))
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    if not runpy.run_path(str(ROOT / "tests/macho_intel_gate.py"))["native_intel"]():
        raise SystemExit("reuse trial requires untranslated native Intel macOS")
    if os.path.lexists(ROOT / ".build"):
        raise ValueError("Intel trial requires a clean checkout without .build")
    identity = metadata(ROOT)
    # The mode uses no cache service/artifact/download. This is a unique and
    # private job-local path shared by two steps of one exact Actions run.
    receipt = args.receipt.resolve()
    if (not args.receipt.is_absolute() or receipt != args.receipt
            or ROOT in receipt.parents or receipt == ROOT):
        raise ValueError("Intel trial requires a canonical, external receipt path")
    started = perf_counter()
    if args.phase == "cold":
        BOOT["audit_anchors"]()
        BOOT["cold_bootstrap"](HOST, prepared=(lambda cache: publish(cache, receipt, identity))
                               if args.mode == "reuse" else None)
        if os.path.lexists(ROOT / ".build"):
            raise ValueError("source-only cold bootstrap polluted its checkout")
    else:
        timed_strict(ROOT, args.mode, receipt, identity)
        if args.mode == "reuse":
            shutil.rmtree(receipt)
    phase(f"{args.phase}-{args.mode}-complete", started)


if __name__ == "__main__":
    main()
