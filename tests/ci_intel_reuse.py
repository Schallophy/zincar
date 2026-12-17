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
from statistics import median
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
PREP_RECORD = "INTEL CI prepared-record "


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
    elapsed = perf_counter() - start
    print(f"INTEL CI phase={label} seconds={elapsed:.3f}", flush=True)
    return elapsed


def timed_preparation(root, mode, receipt, identity):
    cache = root / ".build"
    before = perf_counter()
    if os.path.lexists(cache):
        raise ValueError("Intel strict checkout already has a tools cache")
    expected = receive(receipt, root, identity) if mode == "reuse" else None
    receipt_seconds = phase("strict-receipt-or-empty", before)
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
    tool_seconds = phase("strict-tool-preparation", before)
    pin = digest(canonical(actual))
    print(f"INTEL CI strict-preparation mode={mode} digest={pin}", flush=True)
    return {"digest": pin, "mode": mode, "receipt_seconds": receipt_seconds,
            "tool_seconds": tool_seconds}


def paired_preparation(root, receipt, identity, pairs=3):
    results = {"fresh": [], "reuse": []}
    pinned = None
    script = Path(__file__).relative_to(ROOT)
    for index in range(pairs):
        with tempfile.TemporaryDirectory(prefix="intel-prep-pair-", dir=receipt.parent) as temp:
            scratch = Path(temp).resolve(strict=True)
            checkouts = {}
            started = perf_counter()
            for mode in results:
                dest = scratch / mode
                subprocess.run(["git", "clone", "-q", "--no-hardlinks", "--no-checkout",
                                "--", str(root), str(dest)], cwd=scratch, check=True)
                subprocess.run(["git", "-c", "advice.detachedHead=false", "checkout", "-q",
                                "--detach", identity["revision"]], cwd=dest, check=True)
                if metadata(dest) != identity or os.path.lexists(dest / ".build"):
                    raise ValueError("paired preparation requires a pristine exact checkout")
                checkouts[mode] = dest
            phase("paired-checkout-preflight", started)

            # Compare each role on a separate fresh checkout on the same runner.
            # Alternate AB then BA to reduce systematic order/cache effects.
            modes = list(results)[::(-1 if index % 2 else 1)]
            for mode in modes:
                src = checkouts[mode]
                proc = subprocess.run([*PY, str(src / script), "prepare", mode, str(receipt)],
                                      cwd=src, capture_output=True, timeout=300)
                if proc.returncode:
                    report_worker_error(proc)
                transcript = proc.stdout.decode("utf-8")
                records = [line[len(PREP_RECORD):] for line in transcript.splitlines()
                           if line.startswith(PREP_RECORD)]
                if len(records) != 1:
                    raise ValueError("missing or repeated exact preparation record")
                sample = json.loads(records[0])
                if (sample["mode"] != mode or not HEX.fullmatch(sample["digest"])
                        or any(type(sample[key]) is not float or not 0 <= sample[key] < 300
                               for key in ("receipt_seconds", "tool_seconds"))):
                    raise ValueError("invalid paired preparation record")
                if pinned is None:
                    pinned = sample["digest"]
                elif sample["digest"] != pinned:
                    raise ValueError("fresh and reused preparation tool bytes differ")
                total = sample["receipt_seconds"] + sample["tool_seconds"]
                results[mode].append(total)
                print(f"INTEL CI PAIR sample={index+1} order={','.join(modes)} mode={mode} "
                      f"receipt={sample['receipt_seconds']:.3f}s "
                      f"tools={sample['tool_seconds']:.3f}s total={total:.3f}s digest={pinned}",
                      flush=True)
    fresh, reuse = results["fresh"], results["reuse"]
    savings = median(a-b for a, b in zip(fresh, reuse))
    print(f"INTEL CI PAIR PASS pairs={pairs} fresh_median={median(fresh):.3f}s "
          f"reuse_median={median(reuse):.3f}s median_paired_savings={savings:.3f}s digest={pinned}",
          flush=True)


def report_worker_error(proc):
    print(proc.stdout.decode("utf-8", errors="replace"), end="", flush=True)
    print(proc.stderr.decode("utf-8", errors="replace"), end="", file=sys.stderr, flush=True)
    proc.check_returncode()


def timed_strict(root, mode, receipt, identity):
    timed_preparation(root, mode, receipt, identity)
    before = perf_counter()
    subprocess.run([*PY, str(root / "bin/zincar"), "test", "-j", "4", "--trust", "--strict"],
                   cwd=root, check=True)
    phase("strict-native-suite-and-independent-trust", before)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("cold", "strict", "prepare"))
    parser.add_argument("mode", choices=("fresh", "reuse", "paired"))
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
    if args.phase == "prepare":
        if args.mode == "paired":
            raise ValueError("prepare is a single-role trial worker")
        result = timed_preparation(ROOT, args.mode, receipt, identity)
        print(PREP_RECORD + canonical(result).decode("ascii"), end="", flush=True)
        return
    if args.phase == "cold":
        BOOT["audit_anchors"]()
        BOOT["cold_bootstrap"](HOST, prepared=(lambda cache: publish(cache, receipt, identity))
                               if args.mode in ("reuse", "paired") else None)
        if os.path.lexists(ROOT / ".build"):
            raise ValueError("source-only cold bootstrap polluted its checkout")
    else:
        if args.mode == "paired":
            paired_preparation(ROOT, receipt, identity)
        mode = "reuse" if args.mode == "paired" else args.mode
        timed_strict(ROOT, mode, receipt, identity)
        if mode == "reuse":
            shutil.rmtree(receipt)
    phase(f"{args.phase}-{args.mode}-complete", started)


if __name__ == "__main__":
    main()
