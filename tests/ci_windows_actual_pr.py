"""Opt-in real Windows PR trial; never writes a trusted cache or publishes tools."""
import argparse
from io import BytesIO
import json
import os
from pathlib import Path
import runpy
import stat
import subprocess
from time import perf_counter
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
NATIVE = runpy.run_path(str(ROOT / "tests/ci_main_snapshot_native.py"))
SNAP = NATIVE["SNAP"]
WORKERS = runpy.run_path(str(ROOT / "tests/ci_snapshot_windows_workers.py"))
TARGET = "windows-x86_64"
REPO = "Schallophy/zincar"
REPO_ID = 1500105818
BRANCH_PREFIX = "experiment/windows-snapshot-sample-"
PRODUCER = ".github/workflows/ci-approved-windows-snapshot.yml"
NAMES = {"compiler", "assembler", "runner", "manifest.json"}
LIMIT = 3 * SNAP["MAX_TOOL"] + 2 * SNAP["MAX_MANIFEST"]


def plan(source, event, merge, approved, repo_id):
    pr = event["pull_request"]
    base, head = pr["base"]["sha"], pr["head"]["sha"]
    if (repo_id != REPO_ID or pr["base"]["repo"]["id"] != REPO_ID
            or pr["head"]["repo"]["id"] != REPO_ID or pr["base"]["ref"] != "main"
            or not pr["head"]["ref"].startswith(BRANCH_PREFIX)
            or not all(isinstance(v, str) and SNAP["SHA"].fullmatch(v) for v in (base, head, merge))):
        raise ValueError("wrong repository, PR branch, or exact source identity")
    actual = SNAP["git"](source, "rev-list", "-n1", "--parents", merge).decode("ascii").split()
    if actual != [merge, base, head]:
        raise ValueError("checkout is not the precise GitHub base+head merge")
    SNAP["ensure_clean"](source, merge)
    route = SNAP["decision"](source, base, head, merge)
    if route != "full":
        before, after = (SNAP["tree"](source, value) for value in (base, merge))
        if any(path.startswith(b"tests/") and before.get(path) != after.get(path)
               for path in before.keys() | after.keys()):
            route = "full"  # Test-only changes need specific, not inferred, coverage.
    if route == "full":
        return base, "full", "protected-or-unknown-source-change", None
    if not approved:
        return base, "full", "no-approved-main-snapshot", None
    auth = json.loads(approved)
    if (not isinstance(auth, dict) or set(auth) != {"base", "run", "attempt", "artifact", "manifest"}
            or not isinstance(auth["base"], str) or not SNAP["SHA"].fullmatch(auth["base"])
            or not isinstance(auth["manifest"], str) or not SNAP["DIGEST"].fullmatch(auth["manifest"])
            or any(type(auth[k]) is not int or auth[k] <= 0 for k in ("run", "attempt", "artifact"))):
        raise ValueError("malformed independently approved snapshot pin")
    if auth["base"] != base:
        return base, "full", "approval-is-for-a-different-main", None
    return base, route, "independently-approved-exact-main", auth


def artifact(api, auth, closure):
    run_id, artifact_id = auth["run"], auth["artifact"]
    source = json.loads(api(f"actions/runs/{run_id}"))
    if (source["id"] != run_id or source["run_attempt"] != auth["attempt"]
            or source["head_sha"] != auth["base"] or source["head_branch"] != "main"
            or source["repository"]["id"] != REPO_ID or source["head_repository"]["id"] != REPO_ID
            or source["path"] != PRODUCER or source["event"] != "workflow_dispatch"
            or source["status"] != "completed" or source["conclusion"] != "success"):
        raise ValueError("snapshot producer is not the approved completed canonical main run")
    meta = json.loads(api(f"actions/artifacts/{artifact_id}"))
    owner = meta["workflow_run"]
    if (meta["id"] != artifact_id or meta["name"] != f"zincar-windows-x64-{auth['base']}"
            or owner["id"] != run_id or owner["head_sha"] != auth["base"]
            or owner["repository_id"] != REPO_ID):
        raise ValueError("artifact is not bound to that exact canonical producer")
    if meta["expired"] is True:
        return None
    if (type(meta["size_in_bytes"]) is not int or not 0 < meta["size_in_bytes"] <= LIMIT):
        raise ValueError("snapshot transport exceeds the pilot's size bound")
    return unpack(api(f"actions/artifacts/{artifact_id}/zip"), auth, closure)


def unpack(blob, auth, closure):
    if len(blob) > LIMIT:
        raise ValueError("snapshot archive exceeds pilot bound")
    with ZipFile(BytesIO(blob)) as zipped:
        entries = zipped.infolist()
        if len(entries) != len(NAMES) or {e.filename for e in entries} != NAMES:
            raise ValueError("snapshot has unexpected paths or duplicate members")
        for item in entries:
            mode = stat.S_IFMT(item.external_attr >> 16)
            limit = SNAP["MAX_MANIFEST"] if item.filename == "manifest.json" else SNAP["MAX_TOOL"]
            if mode not in (0, stat.S_IFREG) or not 0 < item.file_size <= limit:
                raise ValueError("snapshot members must be bounded regular files")
        manifest = zipped.read("manifest.json")
        if SNAP["digest"](manifest) != auth["manifest"]:
            raise ValueError("snapshot manifest digest did not match independent approval")
        parsed = json.loads(manifest)
        if type(parsed) is not dict or SNAP["canonical"](parsed) != manifest:
            raise ValueError("snapshot manifest is not canonical")
        tools = parsed.pop("tools", None)
        expected = dict(format="zincar-exact-main-windows-tools-v1", base=auth["base"],
                        target=TARGET, closure=closure, role="approved-current-three-tools")
        if (parsed != expected or not isinstance(tools, dict)
                or set(tools) != NAMES - {"manifest.json"}):
            raise ValueError("snapshot identity or tool set does not match exact base")
        raw = {name: zipped.read(name) for name in sorted(tools)}
        if {key: SNAP["digest"](data) for key, data in raw.items()} != tools:
            raise ValueError("individual snapshot tool digest mismatch")
        return raw


def metric(phase, started, **fields):
    values = " ".join(f"{key}={value}" for key, value in fields.items())
    print(f"WINDOWS PR PILOT phase={phase} seconds={perf_counter()-started:.3f} {values}".rstrip(),
          flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=ROOT)
    args = parser.parse_args()
    if NATIVE["BOOT"]["host_target"]() != TARGET:
        raise ValueError("actual PR pilot requires real Windows x64")
    overall = started = perf_counter()
    event = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text(encoding="utf-8"))
    merge = os.environ["GITHUB_SHA"]
    approval = os.environ.pop("ZINCAR_WINDOWS_PILOT_APPROVAL", "")
    # No credential is inherited by an installer, compiler, JIT or fixture.
    token = os.environ.pop("GH_TOKEN", None)
    os.environ.pop("GITHUB_TOKEN", None)
    base, route, reason, auth = plan(args.source, event, merge, approval,
                                    int(os.environ["GITHUB_REPOSITORY_ID"]))
    metric("eligibility", started, route=route, reason=reason, base=base, merge=merge)
    raw = None
    if auth is not None:
        started = perf_counter()
        if not token:
            raise ValueError("snapshot authorization requires scoped read-only artifact access")

        def api(endpoint):
            return subprocess.check_output(["gh", "api", f"repos/{REPO}/{endpoint}"],
                                           timeout=30, env={**os.environ, "GH_TOKEN": token})

        raw = artifact(api, auth, SNAP["closure"](SNAP["tree"](args.source, base)))
        metric("artifact-verified" if raw is not None else "artifact-expired", started)
        if raw is None:
            route, reason = "full", "approved-artifact-expired"
    if route == "full":
        started = perf_counter()
        NATIVE["ANCHOR"]["cold"](args.source, TARGET)
        metric("independent-cold", started, route=route)
        started = perf_counter()
        NATIVE["installed"](args.source, TARGET)
        metric("native-install-core-jit-abi-and-recovery", started, route=route)
        metric("complete", overall, route=route, reason=reason, accelerated="no")
        return
    started = perf_counter()
    assert raw is not None
    if route == "rebuild":
        pair = {key: raw[key] for key in ("compiler", "assembler")}
        raw.update(NATIVE["current_candidate"](args.source, TARGET, "rebuild", pair, False))
    metric("prepare-exact-current", started, route=route)
    with WORKERS["scratch_arm"]() as scratch:
        scratch.mkdir()
        receipt = NATIVE["audit_receipt"](scratch, TARGET, merge, raw, windows_contract=True)
        spans, elapsed = WORKERS["run_lanes"](
            ROOT / "tests/ci_main_snapshot_native.py", args.source.resolve(), scratch / "p",
            receipt, merge, True)
    for role, (_, seconds) in sorted(spans.items()):
        print(f"WINDOWS PR PILOT phase={role} seconds={seconds:.3f} route={route}", flush=True)
    print(f"WINDOWS PR PILOT phase=native-concurrent seconds={elapsed:.3f} route={route}", flush=True)
    metric("complete", overall, route=route, reason=reason, accelerated="yes",
           recovery="ordinary-required-ci-only")


if __name__ == "__main__":
    main()
