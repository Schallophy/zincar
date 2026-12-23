"""Resolve and verify trusted frozen-predecessor pins for exact PR bases.

The routing job runs ``discover`` on the trusted PR base checkout and emits
only exact-base-SHA coordinates and manifest digests derived from GitHub's
artifact metadata and digest-checked archives. The native job runs ``fetch``
from its own trusted-base worktree, re-verifies the run, workflow, event,
repository, artifact membership and digest metadata against GitHub, decodes
the archive without unpacking to disk, checks the manifest pin and the exact
staged HEAD source recipe, and only then hands the artifact to the fast path.

A missing, expired, not-yet-produced or offline artifact is reported as an
explicit cold-path fallback. Provenance contradictions, digest mismatches and
unsafe archives fail closed instead of quietly falling back.
An unfinished matrix run may provide an artifact only for a target whose own
exact-attempt producer job has completed successfully, including verification,
publication and pin recording. Other targets continue to fall back to cold.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
ROUTE = runpy.run_path(str(ROOT / "tools/ci_platforms.py"))
REPO_ID = 1500105818
WORKFLOW_PATH = ".github/workflows/trusted-anchor.yml"
TARGETS = ("linux-x86_64", "macos-aarch64", "macos-x86_64", "windows-x86_64")
OUTPUT_KEYS = {
    "linux-x86_64": "linux_x86_64",
    "macos-aarch64": "macos_aarch64",
    "macos-x86_64": "macos_x86_64",
    "windows-x86_64": "windows_x86_64",
}
PIN_TYPES = {
    "repository": r"[1-9][0-9]*",
    "workflow": r"[1-9][0-9]*",
    "run": r"[1-9][0-9]*",
    "attempt": r"[1-9][0-9]*",
    "artifact": r"[1-9][0-9]*",
    "revision": r"[0-9a-f]{40}",
    "archive": r"[0-9a-f]{64}",
    "manifest": r"[0-9a-f]{64}",
    "target": "|".join(re.escape(target) for target in TARGETS),
}
HEX64 = re.compile(r"[0-9a-f]{64}")
REV = re.compile(r"[0-9a-f]{40}")
_BUNDLE = None
_FROZEN = None


class Unavailable(RuntimeError):
    """The trusted predecessor cannot be used; take the cold source path."""


def bundle():
    global _BUNDLE
    if _BUNDLE is None:
        _BUNDLE = runpy.run_path(str(ROOT / "tools/ci_anchor_bundle.py"))
    return _BUNDLE


def frozen():
    global _FROZEN
    if _FROZEN is None:
        _FROZEN = runpy.run_path(str(ROOT / "tools/anchor_artifact.py"))
    return _FROZEN


def safe_output(text):
    return "".join(ch if 32 <= ord(ch) < 127 and ch not in "\r\n" else "?" for ch in text)


def gh_bytes(endpoint):
    try:
        proc = subprocess.run(["gh", "api", endpoint], env=os.environ, check=True,
                              capture_output=True, timeout=30)
    except (OSError, subprocess.SubprocessError) as exc:
        detail = ""
        if isinstance(exc, subprocess.CalledProcessError) and exc.stderr:
            detail = ": " + exc.stderr.decode("utf-8", "replace").strip().splitlines()[-1]
        raise Unavailable(f"GitHub API unavailable ({endpoint.split('?')[0]}){detail}") from exc
    return proc.stdout


def gh_json(endpoint):
    raw = gh_bytes(endpoint)
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise Unavailable(f"GitHub API returned invalid JSON ({endpoint.split('?')[0]})") from exc


def validate_pin(doc, target=None):
    if isinstance(doc, str):
        try:
            doc = json.loads(doc)
        except ValueError as exc:
            raise ValueError("invalid trusted predecessor pin JSON") from exc
    if not isinstance(doc, dict) or set(doc) != set(PIN_TYPES):
        raise ValueError("unexpected trusted predecessor pin fields")
    if any(not isinstance(doc[key], str) or not re.fullmatch(pattern, doc[key])
           for key, pattern in PIN_TYPES.items()):
        raise ValueError("invalid trusted predecessor coordinate")
    if doc["repository"] != str(REPO_ID):
        raise ValueError("trusted predecessor belongs to the wrong repository")
    if target is not None and doc["target"] != target:
        raise ValueError("trusted predecessor target mismatch")
    return doc


def pin_document(target, run, artifact, revision, archive, manifest):
    return validate_pin({
        "repository": str(REPO_ID),
        "workflow": str(run["workflow_id"]),
        "run": str(run["id"]),
        "attempt": str(run["run_attempt"]),
        "artifact": str(artifact["id"]),
        "revision": revision,
        "archive": archive,
        "manifest": manifest,
        "target": target,
    }, target)


def positive_int(value):
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def validate_run(run, base, pin=None, *, allow_incomplete=False):
    if not isinstance(run, dict):
        raise ValueError("invalid trusted workflow run metadata")
    repository = run.get("repository")
    head_repository = run.get("head_repository")
    if (not isinstance(repository, dict) or repository.get("id") != REPO_ID
            or not isinstance(head_repository, dict)
            or head_repository.get("id") != REPO_ID):
        raise ValueError("trusted predecessor run belongs to the wrong repository")
    if run.get("head_sha") != base or not REV.fullmatch(base):
        raise ValueError("trusted predecessor run head_sha is not the exact PR base")
    if run.get("head_branch") != "main":
        raise ValueError("trusted predecessor run is not on main")
    if run.get("event") != "push":
        raise ValueError("trusted predecessor run is not a main push")
    if run.get("path") != WORKFLOW_PATH:
        raise ValueError("trusted predecessor run used the wrong workflow")
    if not all(positive_int(run.get(key)) for key in ("id", "workflow_id", "run_attempt")):
        raise ValueError("invalid trusted workflow run identifiers")
    if pin is not None:
        if str(run["workflow_id"]) != pin["workflow"]:
            raise ValueError("trusted predecessor workflow id changed")
        if str(run["id"]) != pin["run"] or str(run["run_attempt"]) != pin["attempt"]:
            raise ValueError("trusted predecessor run or attempt mismatch")
        if pin["revision"] != base:
            raise ValueError("trusted predecessor pin revision is not the PR base")
    complete = run.get("status") == "completed" and run.get("conclusion") == "success"
    incomplete = (allow_incomplete and run.get("status") in ("queued", "in_progress")
                  and run.get("conclusion") is None)
    if not (complete or incomplete):
        # A previously discovered target can become ineligible when another
        # lane fails or the exact attempt is cancelled. Only a structurally
        # valid pinned run may fall back; identity contradictions still fail.
        if (allow_incomplete and pin is not None and run.get("status") == "completed"
                and run.get("conclusion") in ("failure", "cancelled", "timed_out",
                                              "action_required", "startup_failure", "stale")):
            raise Unavailable("trusted producer matrix completed unsuccessfully")
        raise ValueError("trusted predecessor run did not complete successfully")
    return run


def verify_completed_target(jobs_doc, run, base, target):
    """Only the independently successful producer for this exact attempt counts."""
    if not isinstance(jobs_doc, dict) or not isinstance(jobs_doc.get("jobs"), list):
        raise Unavailable("trusted producer job listing is unavailable")
    count = jobs_doc.get("total_count")
    if (not isinstance(count, int) or isinstance(count, bool)
            or count != len(jobs_doc["jobs"]) or count > 100):
        raise Unavailable("trusted producer job listing is incomplete")
    matches = [job for job in jobs_doc["jobs"] if isinstance(job, dict)
               and job.get("name") == f"Freeze {target}"]
    if not matches:
        raise Unavailable("trusted producer target job is not available yet")
    if len(matches) != 1:
        raise ValueError("ambiguous trusted producer target job")
    job = matches[0]
    if (not all(positive_int(job.get(key)) for key in ("id", "run_id", "run_attempt"))
            or job.get("run_id") != run["id"] or job.get("run_attempt") != run["run_attempt"]
            or job.get("head_sha") != base
            or job.get("workflow_name") != "Trusted frozen anchors"):
        raise ValueError("trusted producer target job identity mismatch")
    if job.get("status") != "completed" or job.get("conclusion") != "success":
        raise Unavailable("trusted producer target job has not passed")
    steps = job.get("steps")
    if not isinstance(steps, list):
        raise ValueError("trusted producer target has no step evidence")
    for name in ("Check out exact trusted main revision",
                 "Build predecessor and prove fast/cold parity",
                 "Publish verified predecessor", "Record exact pin coordinates"):
        matching = [step for step in steps if isinstance(step, dict)
                    and step.get("name") == name]
        if (len(matching) != 1 or matching[0].get("status") != "completed"
                or matching[0].get("conclusion") != "success"):
            raise ValueError(f"trusted producer target lacks successful step: {name}")
    return job


def target_jobs_endpoint(run):
    return (f"repos/Schallophy/zincar/actions/runs/{run['id']}"
            f"/attempts/{run['run_attempt']}/jobs?per_page=100")


def validate_artifact(artifact, run, base, target, pin=None):
    if not isinstance(artifact, dict):
        raise ValueError("invalid trusted artifact metadata")
    if not positive_int(artifact.get("id")):
        raise ValueError("invalid trusted artifact id")
    expected_name = f"zincar-frozen-{target}-{run['run_attempt']}"
    if artifact.get("name") != expected_name:
        raise ValueError("trusted artifact name does not match target and attempt")
    expired = artifact.get("expired")
    if not isinstance(expired, bool):
        raise ValueError("invalid trusted artifact expiry metadata")
    if expired:
        raise Unavailable("trusted predecessor artifact expired")
    digest = artifact.get("digest")
    if not isinstance(digest, str) or not re.fullmatch(r"sha256:[0-9a-f]{64}", digest):
        raise ValueError("trusted artifact digest metadata is missing or invalid")
    size = artifact.get("size_in_bytes")
    if not positive_int(size) or size > bundle()["MAX_ARCHIVE"]:
        raise ValueError("trusted artifact size is outside the accepted bounds")
    workflow_run = artifact.get("workflow_run")
    if not isinstance(workflow_run, dict):
        raise ValueError("trusted artifact has no workflow run metadata")
    if (workflow_run.get("id") != run["id"]
            or workflow_run.get("head_sha") != base
            or workflow_run.get("head_branch") != "main"
            or workflow_run.get("repository_id") != REPO_ID
            or workflow_run.get("head_repository_id") != REPO_ID):
        raise ValueError("trusted artifact workflow run metadata mismatch")
    if pin is not None:
        if str(artifact["id"]) != pin["artifact"]:
            raise ValueError("trusted artifact id mismatch")
        if digest != "sha256:" + pin["archive"]:
            raise ValueError("trusted artifact digest does not match the trusted pin")
    return artifact


def archive_digest(artifact):
    return artifact["digest"].split(":", 1)[1]


def select_run(runs_doc, base, *, allow_incomplete=False):
    if not isinstance(runs_doc, dict) or not isinstance(runs_doc.get("workflow_runs"), list):
        raise Unavailable("GitHub workflow run listing is malformed")
    valid = []
    for run in runs_doc["workflow_runs"]:
        try:
            validate_run(run, base, allow_incomplete=allow_incomplete)
        except ValueError:
            continue
        valid.append(run)
    if not valid:
        return None
    valid.sort(key=lambda run: (str(run.get("created_at", "")), run["id"]))
    return valid[-1]


def select_artifact(artifacts_doc, run, base, target):
    if not isinstance(artifacts_doc, dict) or not isinstance(artifacts_doc.get("artifacts"), list):
        raise Unavailable("GitHub artifact listing is malformed")
    matches = []
    expected_name = f"zincar-frozen-{target}-{run['run_attempt']}"
    for artifact in artifacts_doc["artifacts"]:
        if not isinstance(artifact, dict) or artifact.get("name") != expected_name:
            continue
        try:
            validate_artifact(artifact, run, base, target)
        except Unavailable:
            # Expired is an explicit, visible cold fallback reason.
            continue
        matches.append(artifact)
    if not matches:
        return None
    if len({artifact["id"] for artifact in matches}) != 1 or len(matches) != 1:
        raise ValueError("duplicate trusted artifact entries for target")
    return matches[0]


def read_summary(manifest_raw):
    try:
        return json.loads(manifest_raw.decode("utf-8"))
    except (UnicodeDecodeError, ValueError) as exc:
        raise ValueError("invalid canonical predecessor manifest") from exc


def decode_archive(raw, archive_pin, manifest_pin, target):
    if not isinstance(raw, bytes) or not 0 < len(raw) <= bundle()["MAX_ARCHIVE"]:
        raise ValueError("downloaded predecessor archive size is outside the accepted bounds")
    if hashlib.sha256(raw).hexdigest() != archive_pin:
        raise ValueError("downloaded predecessor archive does not match GitHub digest metadata")
    with tempfile.TemporaryDirectory(prefix="zincar-predecessor-") as directory:
        path = Path(directory) / "anchor.zip"
        path.write_bytes(raw)
        # The authoritative archive digest has already been checked. Accept
        # exactly one of the two known inventories, never arbitrary ZIP entries.
        try:
            entries = bundle()["read_archive"](path, archive_pin, frozen()["tool_names"](target))
        except ValueError as exc:
            if str(exc) != "unexpected anchor archive inventory":
                raise
            entries = bundle()["read_archive"](path, archive_pin, frozen()["native_names"](target))
    manifest_raw = entries.get("manifest.json")
    if not isinstance(manifest_raw, bytes):
        raise ValueError("predecessor archive has no manifest")
    if manifest_pin is not None and hashlib.sha256(manifest_raw).hexdigest() != manifest_pin:
        raise ValueError("predecessor manifest does not match the trusted pin")
    return entries, manifest_raw


def verify_checkout(root, expected):
    root = Path(root)
    if not root.is_dir() or root.resolve(strict=True) != root:
        raise ValueError(f"expected a regular source checkout: {root}")
    if not (root / ".git").exists():
        if os.environ.get("GITHUB_ACTIONS") == "true":
            raise ValueError(f"trusted CI checkout is missing Git identity: {root}")
        return
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if not REV.fullmatch(expected or "") or head != expected:
        raise ValueError(f"source checkout {root} is not the exact expected revision")
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=root):
        raise ValueError(f"source checkout is not clean: {root}")
    if os.path.lexists(root / ".build"):
        raise ValueError(f"source checkout already has build products: {root}")


def check_recipe(entries, manifest_raw, target, source_root, base=None):
    """Match the manifest recipe against trusted staging of the exact HEAD source."""
    proof = frozen()
    manifest = read_summary(manifest_raw)
    if not isinstance(manifest, dict):
        raise ValueError("predecessor manifest is not an object")
    if manifest.get("format") == proof["NATIVE_ARTIFACT_FORMAT"]:
        if manifest.get("target") != target or manifest.get("revision") != base:
            raise ValueError("native predecessor target or exact base revision mismatch")
        if os.path.lexists(source_root / "bootstrap.lock") or os.path.lexists(ROOT / "bootstrap.lock"):
            raise Unavailable("native predecessor requires the native source-root route")
        # We validate the trusted base recipe, not a self-asserted PR manifest.
        # A change to bootstrap/provenance/policy sources is always a cold proof.
        changes = subprocess.check_output(
            ["git", "-C", source_root, "diff", "--name-only", "-z", base, "HEAD"])
        if any(ROUTE["cold_path"](path) for path in changes.split(bytes([0])) if path):
            raise Unavailable("native predecessor is not eligible for bootstrap-critical changes")
        source_manifest = entries.get("source.manifest")
        recipe = proof["native_identity"](ROOT, target, base, source_manifest)
        with tempfile.TemporaryDirectory(prefix="zincar-native-predecessor-") as directory:
            folder = Path(directory).resolve() / "verified"
            bundle()["stage"](entries, folder)
            proof["metadata"](folder, target, recipe, manifest_raw_pin(manifest_raw))
        return recipe
    if manifest.get("format") == "zincar-frozen-anchor-v2":
        raise Unavailable("trusted predecessor uses obsolete v2 format")
    if manifest.get("format") != proof["ARTIFACT_FORMAT"]:
        raise ValueError("unexpected predecessor artifact format")
    if manifest.get("target") != target:
        raise ValueError("predecessor artifact target mismatch")
    with tempfile.TemporaryDirectory(prefix="zincar-cold-") as directory:
        work = Path(directory).resolve()
        recipe = proof["stage"](work, target, Path(source_root).resolve(strict=True))
        if not isinstance(manifest, dict) or set(manifest) != set(recipe) | {"tools"}:
            raise ValueError("unexpected predecessor manifest fields")
        if {key: value for key, value in manifest.items() if key != "tools"} != recipe:
            raise Unavailable("trusted predecessor recipe does not match exact HEAD source")
        folder = work / "verified-artifact"
        bundle()["stage"](entries, folder)
        proof["metadata"](folder, target, recipe, manifest_raw_pin(manifest_raw))
    return recipe


def manifest_raw_pin(manifest_raw):
    return hashlib.sha256(manifest_raw).hexdigest()


def discover(base, targets=TARGETS, request_json=None, request_bytes=None):
    """Return exact-base-SHA pins and per-target notes from trusted metadata."""
    request_json = request_json or gh_json
    request_bytes = request_bytes or gh_bytes
    pins, notes = {}, {}
    endpoint = ("repos/Schallophy/zincar/actions/workflows/trusted-anchor.yml/runs"
                f"?head_sha={base}&event=push&branch=main&per_page=20")
    try:
        runs_doc = request_json(endpoint)
        # Prefer a fully successful run when one exists. Only an unfinished
        # run needs the independent, target-specific job verification below.
        run = select_run(runs_doc, base) or select_run(
            runs_doc, base, allow_incomplete=True)
    except Unavailable as exc:
        return {}, {target: str(exc) for target in targets}
    if run is None:
        return {}, {target: "no successful trusted-anchor main push run for exact base revision"
                    for target in targets}
    pending = run["status"] != "completed"
    try:
        jobs = request_json(target_jobs_endpoint(run)) if pending else None
        listing = request_json(f"repos/Schallophy/zincar/actions/runs/{run['id']}/artifacts?per_page=100")
    except Unavailable as exc:
        return {}, {target: str(exc) for target in targets}
    ready = []
    for target in targets:
        try:
            if pending:
                verify_completed_target(jobs, run, base, target)
            artifact = select_artifact(listing, run, base, target)
        except Unavailable as exc:
            notes[target] = str(exc)
            continue
        if artifact is None:
            notes[target] = (f"no unexpired zincar-frozen-{target}-{run['run_attempt']} artifact "
                             f"in trusted run {run['id']}")
            continue
        ready.append((target, artifact))

    # The metadata listing is shared, but each archive has independent
    # immutable pins. Initialize the read-only verifier modules before
    # starting workers, then wait for every verified result. Contradictory
    # metadata or digest errors still abort the whole discovery.
    if not ready:
        return pins, notes
    bundle()
    frozen()

    def fetch(item):
        target, artifact = item
        digest = archive_digest(artifact)
        try:
            raw = request_bytes(f"repos/Schallophy/zincar/actions/artifacts/{artifact['id']}/zip")
        except Unavailable as exc:
            return target, None, str(exc)
        if len(raw) != artifact["size_in_bytes"]:
            raise ValueError("downloaded predecessor size does not match GitHub metadata")
        entries, manifest_raw = decode_archive(raw, digest, None, target)
        manifest = hashlib.sha256(manifest_raw).hexdigest()
        pin = pin_document(target, run, artifact, base, digest, manifest)
        note = f"verified artifact {artifact['id']} from trusted run {run['id']}"
        if pending:
            note += " (independently successful target producer)"
        return target, pin, note

    with ThreadPoolExecutor(max_workers=min(4, len(ready))) as pool:
        for target, pin, note in pool.map(fetch, ready):
            notes[target] = note
            if pin is not None:
                pins[target] = pin
    return pins, notes


def write_outputs(path, values):
    lines = []
    for key, value in values.items():
        text = str(value)
        if "\n" in text or "\r" in text:
            raise ValueError(f"Actions output must be single-line: {key}")
        lines.append(f"{key}={text}\n")
    if path is not None:
        with Path(path).open("a", encoding="ascii") as stream:
            stream.writelines(lines)
    else:
        sys.stdout.writelines(lines)


def write_pair_outputs(values):
    with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="ascii") as stream:
        for key, value in values.items():
            stream.write(f"{key}={safe_output(str(value))}\n")


def scope_main(args):
    if os.environ.get("GITHUB_REPOSITORY_ID") != str(REPO_ID):
        return 0
    if os.environ.get("CI_PR_BASE_REF") not in (None, "main"):
        return 0
    if os.environ.get("CI_PR_BASE_REPO_ID") not in (None, str(REPO_ID)):
        return 0
    if os.environ.get("GITHUB_EVENT_NAME") not in (None, "pull_request"):
        return 0
    if not REV.fullmatch(args.base or ""):
        return 0
    try:
        paths = ROUTE["changed_paths"](args.base, args.head, args.merge)
    except (ValueError, OSError, subprocess.SubprocessError):
        return 0
    if not paths:
        return 0
    targets = (args.target,) if args.target in TARGETS else TARGETS
    if any(ROUTE["cold_path"](path) for path in paths):
        # The cold proof is already mandatory; skip unnecessary API/downloads.
        pins, notes = {}, {target: "bootstrap-critical PR: full cold proof selected"
                           for target in targets}
    else:
        if args.target in TARGETS:
            pins, notes = discover(args.base, targets=(args.target,))
        else:
            pins, notes = discover(args.base)
    values = {}
    for target in targets:
        key = OUTPUT_KEYS[target]
        values[f"pred_{key}"] = (json.dumps(pins[target], sort_keys=True, separators=(",", ":"))
                                 if target in pins else "")
        values[f"pred_note_{key}"] = safe_output(notes.get(target, "trusted predecessor unavailable"))
    write_outputs(args.actions_output, values)
    for target in targets:
        key = OUTPUT_KEYS[target]
        state = "ready" if target in pins else "cold fallback"
        print(f"Trusted predecessor {target}: {state}: {values[f'pred_note_{key}']}", file=sys.stderr)
    return 0


def prepare(pin_text, base, target, source_root, archive_out,
            request_json=None, request_bytes=None):
    request_json = request_json or gh_json
    request_bytes = request_bytes or gh_bytes
    source_root = Path(source_root).resolve(strict=True)
    archive_out = Path(archive_out).resolve()
    pin = validate_pin(pin_text, target)
    if pin["revision"] != base:
        raise ValueError("trusted predecessor revision is not the exact PR base")
    if (ROOT / ".git").exists():
        verify_checkout(ROOT, base)
    elif os.environ.get("GITHUB_ACTIONS") == "true":
        raise ValueError("trusted verifier checkout is missing Git identity")
    expected = os.environ.get("GITHUB_SHA")
    if not expected and (Path(source_root) / ".git").exists():
        expected = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=source_root, text=True).strip()
    verify_checkout(source_root, expected)
    run = validate_run(request_json(f"repos/Schallophy/zincar/actions/runs/{pin['run']}"),
                       base, pin, allow_incomplete=True)
    if run["status"] != "completed":
        verify_completed_target(request_json(target_jobs_endpoint(run)), run, base, target)
    listing = request_json(f"repos/Schallophy/zincar/actions/runs/{run['id']}/artifacts?per_page=100")
    if not isinstance(listing, dict) or not isinstance(listing.get("artifacts"), list):
        raise ValueError("trusted run artifact listing is malformed")
    belonging = [item for item in listing["artifacts"]
                 if isinstance(item, dict) and str(item.get("id")) == pin["artifact"]]
    if len(belonging) != 1:
        raise ValueError("trusted artifact id does not belong to the verified run")
    artifact = request_json(f"repos/Schallophy/zincar/actions/artifacts/{pin['artifact']}")
    validate_artifact(belonging[0], run, base, target, pin)
    validate_artifact(artifact, run, base, target, pin)
    if (belonging[0].get("digest") != artifact.get("digest")
            or belonging[0].get("name") != artifact.get("name")):
        raise ValueError("trusted artifact listing and metadata disagree")
    raw = request_bytes(f"repos/Schallophy/zincar/actions/artifacts/{pin['artifact']}/zip")
    if len(raw) != artifact["size_in_bytes"]:
        raise ValueError("downloaded predecessor size does not match GitHub metadata")
    entries, manifest_raw = decode_archive(raw, pin["archive"], pin["manifest"], target)
    check_recipe(entries, manifest_raw, target, source_root, base)
    if os.path.lexists(archive_out):
        raise ValueError("predecessor archive destination must be new")
    if not archive_out.parent.is_dir() or archive_out.parent.resolve(strict=True) != archive_out.parent:
        raise ValueError("predecessor archive destination parent is invalid")
    if archive_out.resolve(strict=False).is_relative_to(Path(source_root).resolve(strict=True)):
        raise ValueError("predecessor archive must be stored outside the source checkout")
    with tempfile.NamedTemporaryFile(prefix=".predecessor-", dir=archive_out.parent,
                                     delete=False) as stream:
        temporary = Path(stream.name)
        stream.write(raw)
    try:
        temporary.chmod(0o600)
        os.replace(temporary, archive_out)
    except BaseException:
        temporary.unlink(missing_ok=True)
        raise
    return pin


def fetch_main(args):
    try:
        pin = prepare(args.pin, args.base, args.target, args.source_root, args.archive_out)
    except Unavailable as exc:
        reason = safe_output(str(exc))
        print(f"TRUSTED PREDECESSOR FALLBACK: {reason}", flush=True)
        write_pair_outputs({"ready": "false", "reason": reason})
        return 0
    print(f"TRUSTED PREDECESSOR VERIFIED: target={args.target} run={pin['run']} "
          f"attempt={pin['attempt']} artifact={pin['artifact']} revision={pin['revision']} "
          f"archive={pin['archive']} manifest={pin['manifest']}", flush=True)
    write_pair_outputs({
        "ready": "true",
        "reason": "verified exact-base trusted predecessor and matching source recipe",
        "archive_path": Path(args.archive_out).resolve().as_posix(),
        "archive_sha256": pin["archive"],
        "manifest_sha256": pin["manifest"],
        "revision": pin["revision"],
        "run": pin["run"],
        "artifact": pin["artifact"],
    })
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base")
    parser.add_argument("--head")
    parser.add_argument("--merge")
    parser.add_argument("--actions-output", type=Path)
    parser.add_argument("--fetch", action="store_true")
    parser.add_argument("--target", choices=TARGETS)
    parser.add_argument("--pin")
    parser.add_argument("--source-root", type=Path)
    parser.add_argument("--archive-out", type=Path)
    args = parser.parse_args(argv)
    try:
        if args.fetch:
            if not all((args.base, args.target, args.pin, args.source_root, args.archive_out)):
                parser.error("--fetch requires --base --target --pin --source-root --archive-out")
            return fetch_main(args)
        if not all((args.base, args.head, args.merge, args.actions_output)):
            parser.error("routing requires --base --head --merge --actions-output")
        return scope_main(args)
    except (ValueError, OSError, subprocess.SubprocessError) as exc:
        print(f"trusted predecessor: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
