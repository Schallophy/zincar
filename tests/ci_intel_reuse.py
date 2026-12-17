"""Same-job, exact-source Intel CI preparation; every runtime check still runs."""
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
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


JOB_NUMBERS = ("GITHUB_REPOSITORY_ID", "GITHUB_RUN_ID", "GITHUB_RUN_ATTEMPT")
POSITIVE = re.compile(r"[1-9][0-9]*")


def job_identity(env):
    if (env.get("GITHUB_ACTIONS") != "true" or env.get("GITHUB_JOB") != "macos_x64"
            or not REV.fullmatch(env.get("GITHUB_SHA", ""))
            or not all(POSITIVE.fullmatch(env.get(key, "")) for key in JOB_NUMBERS)):
        raise ValueError("Intel CI preparation requires an exact Actions job and checkout")
    return {key: env[key] for key in (*JOB_NUMBERS, "GITHUB_JOB")}


def source_input_digest(root):
    raw = {}
    for path in BOOT["source_inputs"](root):
        key = path.relative_to(root).as_posix()
        if key in raw:
            raise ValueError("duplicate native cold source input")
        raw[key] = digest(read_regular(path, MAX_BYTES))
    return digest(canonical(raw))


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
    executable = Path(sys.executable).resolve(strict=True)
    reference = {"implementation": sys.implementation.name, "version": sys.version,
                 "path": str(executable),
                 "executable": digest(read_regular(executable, MAX_BYTES, executable=True))}
    return {"format": "intel-strict-same-job-prep-v1", "host": HOST, "revision": head,
            "tree": tree, "chain": chain, "staged_inputs": source_input_digest(root),
            "python": reference, "job": job_identity(os.environ)}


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
    manifest = canonical({**identity, "files": file_digests(raw)})
    with tempfile.TemporaryDirectory(prefix="intel-publish-", dir=out.parent) as temp:
        stage = Path(temp) / "prepared"
        stage.mkdir(mode=0o700)
        materialize(stage, raw, identity)
        (stage / "manifest.json").write_bytes(manifest)
        stage.rename(out)
    print(f"INTEL CI verified cold preparation count={len(raw)} digest={digest(canonical(file_digests(raw)))}",
          flush=True)
    return digest(manifest)


def receive(receipt, root, identity, expected_manifest):
    need_dir(receipt)
    data = read_regular(receipt / "manifest.json", 128 * 1024)
    if not HEX.fullmatch(expected_manifest) or digest(data) != expected_manifest:
        raise ValueError("Intel receipt manifest does not match the completed cold step")
    doc = json.loads(data)
    names = set().union(*entries(identity["chain"]))
    files = doc.get("files") if isinstance(doc, dict) else None
    if (canonical(doc) != data or not isinstance(files, dict)
            or doc != {**identity, "files": files} or set(files) != names
            or any(not isinstance(value, str) or not HEX.fullmatch(value)
                   for value in files.values())):
        raise ValueError("Intel receipt identity or inventory mismatch")
    visible = {item.relative_to(receipt).as_posix() for item in receipt.rglob("*")}
    parent_dirs = {parent.as_posix() for name in names for parent in PurePosixPath(name).parents
                   if parent != PurePosixPath(".")}
    if visible != names | parent_dirs | {"manifest.json"}:
        raise ValueError("Intel receipt inventory has unexpected entries")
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


def ci_receipt(root, env):
    # Outside the reference Actions host, use the old clean prep. Never look
    # up a user's other run/checkout or infer a trust source from a cache key.
    if (env.get("GITHUB_ACTIONS") != "true"
            or sys.implementation.name != "cpython" or sys.version_info[:2] != (3, 12)
            or not env.get("RUNNER_TEMP")):
        return None
    context = job_identity(env)
    temp = Path(env["RUNNER_TEMP"])
    if not temp.is_absolute():
        raise ValueError("Actions provided a non-absolute runner temp")
    temp = temp.resolve(strict=True)
    need_dir(temp)
    if temp == root or root in temp.parents:
        raise ValueError("Intel CI receipt must be outside the source checkout")
    run, attempt = (context[key] for key in JOB_NUMBERS[1:])
    return temp / f"zincar-intel-strict-{run}-{attempt}"


def verify_prepared(root, expected, identity):
    cache = root / ".build"
    tools = runpy.run_path(str(root / "bin/zincar"))["Tools"](HOST, "auto")
    if any(check() for check in (tools.seed_stale, tools.c1_stale, tools.asm_stale, tools.base_stale)):
        raise ValueError("transferred Intel tools are stale in the receiving checkout")

    def stamps():
        return {name: (item.st_ino, item.st_mtime_ns) for name in expected
                for item in ((cache / name).stat(),)}

    prior = stamps()
    tools.ensure_tools()
    tools.ensure_test_tools()
    if prior != stamps() or expected != file_digests(contents(cache, identity)):
        raise ValueError("strict preparation rebuilt or changed a transferred tool")
    print(f"INTEL CI strict preparation reused verified native bytes "
          f"digest={digest(canonical(expected))}", flush=True)


def cold(root, receipt):
    if receipt is None:
        subprocess.run([*PY, "tests/ci_source_install.py", "cold", HOST], cwd=root, check=True)
        return
    identity = metadata(root)
    output = Path(os.environ["GITHUB_OUTPUT"])
    if not output.is_absolute():
        raise ValueError("Actions cold step output must be absolute")
    recorded = []

    def record(cache):
        if source_input_digest(cache.parent) != identity["staged_inputs"]:
            raise ValueError("verified Intel cold stage differs from the exact checkout inputs")
        recorded.append(publish(cache, receipt, identity))

    BOOT["audit_anchors"]()
    BOOT["cold_bootstrap"](HOST, source_root=root, prepared=record)
    if os.path.lexists(root / ".build") or len(recorded) != 1:
        raise ValueError("source-only cold bootstrap did not leave only the intended receipt")
    with output.open("a", encoding="ascii") as stream:
        stream.write(f"manifest_sha256={recorded[0]}\n")


def strict(root, receipt):
    if receipt is None or not os.path.lexists(receipt):
        print("INTEL CI no same-job preparation receipt; rebuilding from source for strict",
              flush=True)
        subprocess.run([*PY, "tests/ci_source_install.py", "verify", HOST], cwd=root, check=True)
        used = False
    else:
        identity = metadata(root)
        start = perf_counter()
        expected = receive(receipt, root, identity,
                           os.environ.get("ZINCAR_INTEL_COLD_MANIFEST", ""))
        verify_prepared(root, expected, identity)
        print(f"INTEL CI strict receipt verification and preparation {perf_counter()-start:.3f}s",
              flush=True)
        used = True
    try:
        # Never copy a test runner/result or replace trust with a receipt.
        subprocess.run([*PY, str(root / "bin/zincar"), "test", "-j", "4", "--trust", "--strict"],
                       cwd=root, check=True)
    finally:
        if used:
            shutil.rmtree(receipt)



def installed(root, receipt):
    # This allowlist decision comes from the verified PR base Git tree, not
    # from a file or instruction in the incoming checkout. Missing/unknown
    # decisions and non-PR runs always invoke the public from-empty installer.
    eligible = (os.environ.get("GITHUB_EVENT_NAME") == "pull_request"
                and os.environ.get("GITHUB_BASE_REF") == "main"
                and os.environ.get("ZINCAR_INTEL_INSTALL_ROUTE") == "receipt")
    if not eligible or receipt is None or not os.path.lexists(receipt):
        reason = "not admitted by the trusted PR base" if not eligible else "no same-job receipt"
        print(f"INTEL CI install route=from-empty reason={reason}", flush=True)
        subprocess.run([*PY, "tests/ci_source_install.py", "installed", HOST], cwd=root, check=True)
        return

    live = runpy.run_path(str(root / "tests/ci_intel_live_install.py"))
    before = live["publish_live"](root, receipt, os.environ.get("ZINCAR_INTEL_COLD_MANIFEST", ""))
    print("INTEL CI install route=verified-live-rebuild", flush=True)
    runpy.run_path(str(root / "tests/ci_source_install.py"))["posix_installed"](HOST)
    if live["actual_fingerprint"](root) != before:
        raise ValueError("native acceptance changed the published Intel install")
    # Strict in its separate checkout consumes another copy and keeps full
    # independent trust. Only strict removes the shared receipt.


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("phase", choices=("cold", "installed", "strict"))
    args = parser.parse_args()
    if not runpy.run_path(str(ROOT / "tests/macho_intel_gate.py"))["native_intel"]():
        raise SystemExit("native Intel CI phases require untranslated native Intel macOS")
    if os.path.lexists(ROOT / ".build") or os.path.lexists(ROOT / ".cache"):
        raise ValueError("native Intel CI phase requires a clean checkout without build or test cache")
    receipt = ci_receipt(ROOT, os.environ)
    {"cold": cold, "installed": installed, "strict": strict}[args.phase](ROOT, receipt)


if __name__ == "__main__":
    main()
