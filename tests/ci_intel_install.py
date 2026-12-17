"""Optional Intel proof: reuse current cold tools only for install publication."""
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
    runtime = {"implementation": sys.implementation.name, "version": sys.version,
               "binary_sha256": digest(Path(sys.executable).resolve(strict=True).read_bytes())}
    job = {key: os.environ.get(key, "") for key in
           ("GITHUB_REPOSITORY_ID", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT", "GITHUB_JOB")}
    return {"format": "intel-exact-run-install-v1", "host": HOST, "revision": head,
            "tree": tree, "chain": chain, "runtime": runtime, "job": job}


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
        raise ValueError("Intel install checkout must be cold before receipt installation")
    with tempfile.TemporaryDirectory(prefix=".ci-intel-import-", dir=root) as temp:
        stage = Path(temp) / "prepared"
        stage.mkdir(mode=0o700)
        materialize(stage, raw, identity)
        stage.rename(dest)
    return files


def installed_pin(root):
    cache = root / ".build"
    jt = runpy.run_path(str(root / "tools/jit_tools.py"))
    data, error = jt["validate_installed"](root, cache, HOST)
    if error or not data:
        raise ValueError(error or "installed JIT manifest absent")
    compiler, assembler = (read_regular(cache / name, MAX_BYTES, executable=True)
                           for name in ("zincar1.macos", "zincar-as.macos"))
    return {"compiler": digest(compiler), "assembler": digest(assembler),
            "jit_version": jt["source_version"](root, HOST)}


def publish_verified(root, receipt, identity):
    files = receive(receipt, root, identity)
    cache = root / ".build"
    tools = runpy.run_path(str(root / "bin/zincar"))["Tools"](HOST, "auto")
    if any(check() for check in (tools.seed_stale, tools.c1_stale, tools.asm_stale, tools.base_stale)):
        raise ValueError("verified install preparation must not trigger another bootstrap")
    # The independent cold verifier compared these normal test-pair files
    # with the trust build's exact compiler/assembler on both build paths.
    # Use the real publication helper, including native Clang JIT + manifest,
    # and remove strict-preparation artifacts not present in a public install.
    BOOT["publish_posix_install"](root, HOST, cache / "test/zincar1", cache / "test/zincar-as")
    shutil.rmtree(cache / "test")
    observed = installed_pin(root)
    expected = {"compiler": files["test/zincar1"], "assembler": files["test/zincar-as"]}
    if observed["compiler"] != expected["compiler"] or observed["assembler"] != expected["assembler"]:
        raise ValueError("installed pair differs from the independently verified cold pair")
    return observed


def measure(label, start):
    time = perf_counter() - start
    print(f"INTEL INSTALL phase={label} seconds={time:.3f}", flush=True)
    return time


def clone(root, dest, identity):
    subprocess.run(["git", "clone", "-q", "--no-hardlinks", "--no-checkout",
                    "--", str(root), str(dest)], cwd=dest.parent, check=True)
    subprocess.run(["git", "-c", "advice.detachedHead=false", "checkout", "-q", "--detach",
                    identity["revision"]], cwd=dest, check=True)
    if metadata(dest) != identity or os.path.lexists(dest / ".build"):
        raise ValueError("comparison clone is not pristine exact-source Intel input")


def compare(root, receipt, identity):
    sample = {"source": [], "receipt": []}
    fingerprint = None
    for index in range(2):
        with tempfile.TemporaryDirectory(prefix="intel-install-pair-", dir=receipt.parent) as tmp:
            scratch = Path(tmp).resolve(strict=True)
            destinations = {label: scratch / label for label in sample}
            started = perf_counter()
            for checkout in destinations.values():
                clone(root, checkout, identity)
            measure("paired-checkout-preflight", started)
            for label in list(sample)[::(-1 if index % 2 else 1)]:
                checkout = destinations[label]
                started = perf_counter()
                if label == "source":
                    subprocess.run([*PY, "tools/bootstrap.py", "--install"], cwd=checkout, check=True)
                    result = installed_pin(checkout)
                else:
                    # Launch exactly the same entry point as the installed
                    # verification arm, with the candidate's checkout cwd.
                    command = [*PY, "tests/ci_intel_install.py", "publish", str(receipt)]
                    output = subprocess.check_output(command, cwd=checkout)
                    print(output.decode("utf-8"), end="", flush=True)
                    result = installed_pin(checkout)
                sample[label].append(measure(f"pair-{index+1}-{label}", started))
                if fingerprint is None:
                    fingerprint = result
                elif fingerprint != result:
                    raise ValueError("from-empty installer and cold receipt installed different tools")
    print(f"INTEL INSTALL PAIR PASS source={sample['source']} receipt={sample['receipt']} "
          f"identity={digest(canonical(fingerprint))}", flush=True)
    return fingerprint


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("cold", "paired-installed", "publish"))
    parser.add_argument("receipt", type=Path)
    args = parser.parse_args()
    is_native = runpy.run_path(str(ROOT / "tests/macho_intel_gate.py"))["native_intel"]
    if not is_native() or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12):
        raise SystemExit("publication trial requires native Intel macOS and reference CPython 3.12")
    if (not args.receipt.is_absolute() or args.receipt != args.receipt.resolve()
            or ROOT == args.receipt or ROOT in args.receipt.parents):
        raise ValueError("publication trial requires canonical external receipt path")
    if os.path.lexists(ROOT / ".build"):
        raise ValueError("publication trial requires a pristine source checkout")
    identity = metadata(ROOT)
    started = perf_counter()
    if args.phase == "cold":
        BOOT["audit_anchors"]()
        BOOT["cold_bootstrap"](HOST, prepared=lambda cache: publish(cache, args.receipt, identity))
        if os.path.lexists(ROOT / ".build"):
            raise ValueError("publication trial wrote tools into its cold checkout")
    else:
        expected = compare(ROOT, args.receipt, identity) if args.phase == "paired-installed" else None
        published = publish_verified(ROOT, args.receipt, identity)
        if expected is not None and published != expected:
            raise ValueError("final installed checkout differs from paired installer proof")
        if args.phase == "paired-installed":
            tested = perf_counter()
            runpy.run_path(str(ROOT / "tests/ci_source_install.py"))["posix_installed"](HOST)
            if installed_pin(ROOT) != published:
                raise ValueError("native acceptance rebuilt or replaced the installed pair")
            measure("actual-native-jit-assembler-core", tested)
            shutil.rmtree(args.receipt)
    measure(args.phase, started)


if __name__ == "__main__":
    main()
