"""Exercise trusted predecessor discovery, provenance and exact-recipe checks."""
import hashlib
import json
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from unittest import mock
import warnings
import zipfile

ROOT = Path(__file__).resolve().parents[1]
TRIAL = runpy.run_path(str(ROOT / "tools/ci_intel_anchor_pin.py"))
FROZEN = runpy.run_path(str(ROOT / "tools/anchor_artifact.py"))
BASE = "a" * 40
TARGET = "linux-x86_64"

# Exercise the old authorization protocol even after its production snapshots
# are removed. Its recipe fixture is then synthetic, while native receipt
# tests below exercise the new exact-base/source verification contract.
if not (ROOT / "bootstrap.lock").exists():
    def historical_recipe(work, target, source):
        return {"format": FROZEN["ARTIFACT_FORMAT"], "target": target,
                "chain": [{"name": "historical-fixture"}],
                "recipe": {"fixture": "a" * 64}}

    FROZEN["stage"] = historical_recipe
    TRIAL["frozen"].__globals__["_FROZEN"] = FROZEN


def sha(data):
    return hashlib.sha256(data).hexdigest()


def make_archive(entries):
    with tempfile.TemporaryDirectory(prefix="predecessor-zip-") as directory:
        path = Path(directory) / "anchor.zip"
        with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                for name, payload in entries.items():
                    archive.writestr(name, payload)
        return path.read_bytes()


def run_doc(base=BASE, **changes):
    doc = {
        "id": 4001,
        "workflow_id": 5001,
        "run_attempt": 1,
        "head_sha": base,
        "head_branch": "main",
        "event": "push",
        "status": "completed",
        "conclusion": "success",
        "path": ".github/workflows/trusted-anchor.yml",
        "repository": {"id": 1500105818},
        "head_repository": {"id": 1500105818},
        "created_at": "2026-12-21T00:00:00Z",
    }
    doc.update(changes)
    return doc


def producer_job(run, target=TARGET, **changes):
    job = {
        "id": 8001, "run_id": run["id"], "run_attempt": run["run_attempt"],
        "head_sha": run["head_sha"], "name": f"Freeze {target}",
        "workflow_name": "Trusted frozen anchors", "status": "completed",
        "conclusion": "success",
        "steps": [{"name": name, "status": "completed", "conclusion": "success"}
                  for name in ("Check out exact trusted main revision",
                               "Build predecessor and prove fast/cold parity",
                               "Publish verified predecessor", "Record exact pin coordinates")],
    }
    job.update(changes)
    return job


def job_listing(*jobs):
    return {"total_count": len(jobs), "jobs": list(jobs)}


def artifact_doc(raw, target=TARGET, run=None, manifest=None, **changes):
    run = run or run_doc()
    doc = {
        "id": 9001,
        "name": f"zincar-frozen-{target}-{run['run_attempt']}",
        "size_in_bytes": len(raw),
        "expired": False,
        "digest": "sha256:" + sha(raw),
        "workflow_run": {
            "id": run["id"],
            "head_sha": run["head_sha"],
            "head_branch": "main",
            "repository_id": 1500105818,
            "head_repository_id": 1500105818,
        },
    }
    doc.update(changes)
    return doc


def pin_for(artifact, run=None, base=BASE, target=TARGET, manifest=None):
    run = run or run_doc(base=base)
    manifest = manifest or "b" * 64
    return TRIAL["pin_document"](target, run, artifact, base,
                                 artifact["digest"].split(":", 1)[1], manifest)


class Fixtures:
    recipe = None
    entries = None
    manifest = None
    archive = None

    @classmethod
    def prepare(cls):
        if cls.recipe is not None:
            return
        with tempfile.TemporaryDirectory(prefix="zincar-cold-") as directory:
            cls.recipe = FROZEN["stage"](Path(directory).resolve(), TARGET, ROOT)
        names = FROZEN["tool_names"](TARGET)
        tools = {name: ("tool bytes " + name).encode("ascii") for name in names}
        cls.manifest = FROZEN["json_bytes"]({
            **cls.recipe,
            "tools": {name: sha(payload) for name, payload in tools.items()},
        })
        cls.entries = {"manifest.json": cls.manifest, **tools}
        cls.archive = make_archive(cls.entries)


class NativeReceiptTests(unittest.TestCase):
    def test_native_exact_inventory_and_base_and_source_gate(self):
        names = FROZEN["native_names"](TARGET)
        source = b"verified source fixture\n"
        identity = {"format": FROZEN["NATIVE_ARTIFACT_FORMAT"], "target": TARGET,
                    "revision": BASE, "source_manifest_sha256": sha(source)}
        tools = {names[0]: b"cc", names[1]: b"as", "source.manifest": source}
        raw = FROZEN["json_bytes"]({**identity, "tools": {
            name: sha(data) for name, data in tools.items()}})
        entries = {"manifest.json": raw, **tools}
        archive = make_archive(entries)
        decoded, verified = TRIAL["decode_archive"](archive, sha(archive), sha(raw), TARGET)
        self.assertEqual(decoded, entries)
        self.assertEqual(verified, raw)
        with tempfile.TemporaryDirectory() as td:
            base = Path(td).resolve()
            candidate = base / "pr"
            candidate.mkdir()
            recipe = mock.Mock(return_value=identity)
            proof = {**FROZEN, "native_identity": recipe}
            check = TRIAL["check_recipe"]
            with mock.patch.dict(check.__globals__, {"ROOT": base, "frozen": lambda: proof}), \
                    mock.patch.object(subprocess, "check_output", return_value=b"lib/math.zcr\0"):
                self.assertEqual(check(decoded, raw, TARGET, candidate, BASE), identity)
                recipe.assert_called_once_with(base, TARGET, BASE, source)
                with self.assertRaisesRegex(ValueError, "exact base revision"):
                    check(decoded, raw, TARGET, candidate, "b" * 40)
                with mock.patch.object(subprocess, "check_output",
                                       return_value=b"tools/bootstrap.sh\0"):
                    with self.assertRaisesRegex(TRIAL["Unavailable"], "bootstrap-critical"):
                        check(decoded, raw, TARGET, candidate, BASE)
                altered = {**decoded, names[0]: b"wrong compiler"}
                with self.assertRaisesRegex(ValueError, "tool digest mismatch"):
                    check(altered, raw, TARGET, candidate, BASE)
                (candidate / "bootstrap.lock").write_bytes(b"")
                with self.assertRaisesRegex(TRIAL["Unavailable"], "native source-root"):
                    check(decoded, raw, TARGET, candidate, BASE)


class PinTests(unittest.TestCase):
    def test_incomplete_run_requires_exact_successful_target_and_steps(self):
        run = run_doc(status="queued", conclusion=None)
        with self.assertRaises(ValueError):
            TRIAL["validate_run"](run, BASE)
        self.assertEqual(TRIAL["validate_run"](run, BASE, allow_incomplete=True), run)
        job = producer_job(run)
        verify = TRIAL["verify_completed_target"]
        self.assertEqual(verify(job_listing(job), run, BASE, TARGET), job)
        for bad in (producer_job(run, status="in_progress", conclusion=None),
                    producer_job(run, conclusion="failure"),
                    producer_job(run, target="macos-x86_64")):
            with self.assertRaises(TRIAL["Unavailable"]):
                verify(job_listing(bad), run, BASE, TARGET)
        for change in ({"run_id": 42}, {"run_attempt": 2}, {"run_attempt": True},
                       {"head_sha": "b" * 40},
                       {"workflow_name": "Other workflow"}, {"steps": []},
                       {"steps": [{**step, "conclusion": "failure"}
                                  for step in job["steps"]]}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                verify(job_listing({**job, **change}), run, BASE, TARGET)
        with self.assertRaises(ValueError):
            verify(job_listing(job, job), run, BASE, TARGET)
        with self.assertRaises(TRIAL["Unavailable"]):
            verify({"total_count": 2, "jobs": [job]}, run, BASE, TARGET)

    def test_pin_schema_rejects_wrong_repository_target_and_fields(self):
        Fixtures.prepare()
        run = run_doc()
        artifact = artifact_doc(Fixtures.archive, run=run)
        pin = pin_for(artifact, run=run, manifest=sha(Fixtures.manifest))
        self.assertEqual(TRIAL["validate_pin"](pin, TARGET), pin)
        self.assertEqual(TRIAL["validate_pin"](json.dumps(pin), TARGET), pin)
        bad = {**pin, "target": "macos-x86_64"}
        with self.assertRaisesRegex(ValueError, "target mismatch"):
            TRIAL["validate_pin"](bad, TARGET)
        for change in ({"repository": "2"}, {"run": "0"}, {"workflow": "../x"},
                       {"revision": "a" * 39}, {"archive": "A" * 64},
                       {"extra": "field"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                TRIAL["validate_pin"]({**pin, **change}, TARGET)
        missing = dict(pin)
        del missing["manifest"]
        with self.assertRaisesRegex(ValueError, "fields"):
            TRIAL["validate_pin"](missing, TARGET)

    def test_run_and_artifact_metadata_must_be_exact_trusted_main_push(self):
        Fixtures.prepare()
        run = run_doc()
        artifact = artifact_doc(Fixtures.archive, run=run)
        pin = pin_for(artifact, run=run, manifest=sha(Fixtures.manifest))
        self.assertEqual(TRIAL["validate_run"](run, BASE, pin), run)
        for change in (
                {"event": "pull_request"}, {"head_sha": "b" * 40},
                {"head_branch": "topic"}, {"conclusion": "failure"},
                {"status": "in_progress"}, {"path": ".github/workflows/other.yml"},
                {"repository": {"id": 2}}, {"head_repository": {"id": 2}},
                {"run_attempt": 2}, {"workflow_id": 2}, {"id": 2}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                TRIAL["validate_run"]({**run, **change}, BASE, pin)
        self.assertEqual(TRIAL["validate_artifact"](artifact, run, BASE, TARGET, pin),
                         artifact)
        for change in (
                {"id": 9002}, {"name": "other"},
                {"digest": "sha256:" + "0" * 64}, {"size_in_bytes": 0},
                {"size_in_bytes": 24 * 1024 * 1024 + 1},
                {"expired": True}, {"expired": "false"},
                {"workflow_run": {**artifact["workflow_run"], "id": 2}},
                {"workflow_run": {**artifact["workflow_run"], "head_sha": "b" * 40}},
                {"workflow_run": {**artifact["workflow_run"], "head_branch": "topic"}},
                {"workflow_run": {**artifact["workflow_run"], "repository_id": 2}},
                {"workflow_run": {**artifact["workflow_run"], "head_repository_id": 2}}):
            with self.subTest(change=change):
                if change.get("expired") is True:
                    with self.assertRaises(TRIAL["Unavailable"]):
                        TRIAL["validate_artifact"]({**artifact, **change}, run, BASE,
                                                   TARGET, pin)
                else:
                    with self.assertRaises(ValueError):
                        TRIAL["validate_artifact"]({**artifact, **change}, run, BASE,
                                                   TARGET, pin)

    def test_select_run_and_artifact_filter_untrusted_rows_deterministically(self):
        Fixtures.prepare()
        bad = [run_doc(event="pull_request"), run_doc(conclusion="failure"),
               run_doc(repository={"id": 2}), run_doc(head_sha="b" * 40)]
        good_old = run_doc(id=10, created_at="2026-12-20T00:00:00Z")
        good_new = run_doc(id=11, created_at="2026-12-21T00:00:00Z")
        chosen = TRIAL["select_run"]({"workflow_runs": [*bad, good_old, good_new]}, BASE)
        self.assertEqual(chosen["id"], 11)
        self.assertIsNone(TRIAL["select_run"]({"workflow_runs": bad}, BASE))
        run = run_doc()
        artifact = artifact_doc(Fixtures.archive, run=run)
        expired = artifact_doc(Fixtures.archive, run=run,
                               **{"id": 9002, "expired": True})
        other = artifact_doc(Fixtures.archive, run=run,
                             **{"id": 9003, "name": "unrelated-artifact"})
        selected = TRIAL["select_artifact"](
            {"artifacts": [expired, other, artifact]}, run, BASE, TARGET)
        self.assertEqual(selected["id"], artifact["id"])
        self.assertIsNone(TRIAL["select_artifact"](
            {"artifacts": [expired, other]}, run, BASE, TARGET))
        wrong_run = artifact_doc(Fixtures.archive, run=run,
                                 **{"id": 9004, "workflow_run": {
                                     **artifact["workflow_run"], "head_sha": "b" * 40}})
        with self.assertRaisesRegex(ValueError, "metadata mismatch"):
            TRIAL["select_artifact"]({"artifacts": [wrong_run]}, run, BASE, TARGET)


class DiscoveryTests(unittest.TestCase):
    def setUp(self):
        Fixtures.prepare()
        self.run_meta = run_doc()
        self.artifact = artifact_doc(Fixtures.archive, run=self.run_meta,
                                     manifest=Fixtures.manifest)
        self.run_listing = {"workflow_runs": [self.run_meta]}
        self.artifact_listing = {"artifacts": [self.artifact]}

    def discover(self, **overrides):
        run_listing = overrides.get("run_listing", self.run_listing)
        artifact_listing = overrides.get("artifact_listing", self.artifact_listing)
        jobs = overrides.get("jobs", job_listing())
        raw = overrides.get("raw", Fixtures.archive)

        def request_json(endpoint):
            if "/runs?" in endpoint or endpoint.endswith("/runs"):
                return run_listing
            if endpoint.endswith("/artifacts?per_page=100"):
                return artifact_listing
            if "/attempts/" in endpoint and endpoint.endswith("/jobs?per_page=100"):
                return jobs
            raise AssertionError(endpoint)

        def request_bytes(endpoint):
            if isinstance(raw, BaseException):
                raise raw
            return raw

        return TRIAL["discover"](BASE, (TARGET,), request_json=request_json,
                                 request_bytes=request_bytes)

    def test_exact_base_archive_produces_trusted_pin_and_manifest_digest(self):
        pins, notes = self.discover()
        pin = pins[TARGET]
        self.assertEqual(pin["run"], "4001")
        self.assertEqual(pin["attempt"], "1")
        self.assertEqual(pin["artifact"], "9001")
        self.assertEqual(pin["revision"], BASE)
        self.assertEqual(pin["archive"], sha(Fixtures.archive))
        self.assertEqual(pin["manifest"], sha(Fixtures.manifest))
        self.assertIn("verified artifact", notes[TARGET])

    def test_incomplete_matrix_only_resolves_a_successful_target(self):
        run = run_doc(status="in_progress", conclusion=None)
        listing = {"workflow_runs": [run]}
        jobs = job_listing(producer_job(run), producer_job(
            run, target="macos-x86_64", status="queued", conclusion=None))
        pins, notes = self.discover(run_listing=listing, jobs=jobs)
        self.assertIn(TARGET, pins)
        self.assertIn("independently successful target producer", notes[TARGET])
        pins, notes = self.discover(run_listing=listing,
                                    jobs=job_listing(producer_job(run, conclusion="failure")))
        self.assertEqual(pins, {})
        self.assertIn("has not passed", notes[TARGET])
        with self.assertRaises(ValueError):
            self.discover(run_listing=listing,
                          jobs=job_listing(producer_job(run, run_attempt=9)))

    def test_missing_expired_or_offline_predecessor_is_visible_fallback(self):
        pins, notes = self.discover(run_listing={"workflow_runs": []})
        self.assertEqual(pins, {})
        self.assertIn("no successful trusted-anchor", notes[TARGET])
        expired = artifact_doc(Fixtures.archive, run=self.run_meta,
                               **{"expired": True})
        pins, notes = self.discover(artifact_listing={"artifacts": [expired]})
        self.assertEqual(pins, {})
        self.assertIn("no unexpired", notes[TARGET])
        pins, notes = self.discover(raw=TRIAL["Unavailable"]("offline"))
        self.assertEqual(pins, {})
        self.assertIn("offline", notes[TARGET])
        pins, notes = self.discover(run_listing={"workflow_runs": [run_doc(event="pull_request")]})
        self.assertEqual(pins, {})
        self.assertIn("no successful trusted-anchor", notes[TARGET])

    def test_archive_digest_mismatch_is_a_loud_failure(self):
        tampered = Fixtures.archive[:-1] + bytes([Fixtures.archive[-1] ^ 1])
        with self.assertRaisesRegex(ValueError, "archive does not match"):
            self.discover(raw=tampered)

    def test_independent_ready_archives_download_concurrently_and_fail_closed(self):
        target2 = "macos-aarch64"
        recipe2 = {**Fixtures.recipe, "target": target2}
        manifest2 = FROZEN["json_bytes"]({**recipe2, "tools": {
            name: sha(payload) for name, payload in Fixtures.entries.items()
            if name != "manifest.json"}})
        archive2 = make_archive({**Fixtures.entries, "manifest.json": manifest2})
        artifact2 = artifact_doc(archive2, target=target2, run=self.run_meta, id=9002)
        listing = {"artifacts": [self.artifact, artifact2]}

        def request_json(endpoint):
            if "/runs?" in endpoint:
                return self.run_listing
            if endpoint.endswith("/artifacts?per_page=100"):
                return listing
            raise AssertionError(endpoint)

        def execute(second):
            barrier = threading.Barrier(2, timeout=5)

            def fetch(endpoint):
                barrier.wait()
                if endpoint.endswith("/9001/zip"):
                    return Fixtures.archive
                if isinstance(second, BaseException):
                    raise second
                return second

            return TRIAL["discover"](BASE, (TARGET, target2), request_json=request_json,
                                     request_bytes=fetch)

        pins, _ = execute(archive2)
        self.assertEqual(set(pins), {TARGET, target2})
        self.assertEqual(pins[target2]["manifest"], sha(manifest2))
        pins, notes = execute(TRIAL["Unavailable"]("target unavailable"))
        self.assertEqual(set(pins), {TARGET})
        self.assertIn("target unavailable", notes[target2])
        with self.assertRaisesRegex(ValueError, "archive does not match"):
            execute(archive2[:-1] + bytes([archive2[-1] ^ 1]))


class FetchTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Fixtures.prepare()
        cls.run_meta = run_doc()
        cls.artifact = artifact_doc(Fixtures.archive, run=cls.run_meta,
                                    manifest=Fixtures.manifest)
        cls.pin = pin_for(cls.artifact, run=cls.run_meta,
                          manifest=sha(Fixtures.manifest))

    def api(self, artifact=None, listing=None, raw=None, run=None, jobs=None):
        artifact = artifact or self.artifact
        run = run or self.run_meta
        jobs = jobs or job_listing()
        listing = listing if listing is not None else {"artifacts": [artifact]}
        raw = Fixtures.archive if raw is None else raw

        def request_json(endpoint):
            if endpoint.endswith(f"/runs/{self.run_meta['id']}"):
                return run
            if "/attempts/" in endpoint and endpoint.endswith("/jobs?per_page=100"):
                return jobs
            if endpoint.endswith(f"/runs/{self.run_meta['id']}/artifacts?per_page=100"):
                return listing
            if endpoint.endswith(f"/artifacts/{artifact['id']}"):
                return artifact
            raise AssertionError(endpoint)

        def request_bytes(endpoint):
            if isinstance(raw, BaseException):
                raise raw
            return raw

        return request_json, request_bytes

    def prepare(self, *, pin=None, target=TARGET, archive_root=None, **api):
        request_json = api.pop("request_json", None)
        request_bytes = api.pop("request_bytes", None)
        default_json, default_bytes = self.api(**api)
        request_json = request_json or default_json
        request_bytes = request_bytes or default_bytes
        directory = tempfile.TemporaryDirectory(prefix="predecessor-fetch-")
        self.addCleanup(directory.cleanup)
        out = Path(directory.name) / "predecessor.zip"
        if archive_root is not None:
            out = archive_root / "predecessor.zip"
        with mock.patch.dict(TRIAL["prepare"].__globals__,
                             {"verify_checkout": lambda *_: None}):
            result = TRIAL["prepare"](pin or json.dumps(self.pin), BASE, target, ROOT,
                                      out, request_json=request_json,
                                      request_bytes=request_bytes)
        return result, out

    def test_fetch_rechecks_incomplete_target_evidence(self):
        run = run_doc(status="queued", conclusion=None)
        result, out = self.prepare(run=run, jobs=job_listing(producer_job(run)))
        self.assertEqual(result, self.pin)
        self.assertEqual(out.read_bytes(), Fixtures.archive)
        for change in ({"conclusion": "failure"}, {"status": "queued", "conclusion": None}):
            with self.assertRaises(TRIAL["Unavailable"]):
                self.prepare(run=run, jobs=job_listing(producer_job(run, **change)))
        with self.assertRaises(ValueError):
            self.prepare(run=run, jobs=job_listing(producer_job(run, run_attempt=2)))
        # A matrix that fails after routing is no longer eligible; force a
        # real cold fallback. A different pinned attempt is still a mismatch.
        with self.assertRaisesRegex(TRIAL["Unavailable"], "completed unsuccessfully"):
            self.prepare(run=run_doc(conclusion="failure"))
        with self.assertRaises(ValueError):
            self.prepare(run=run_doc(conclusion="failure", run_attempt=2))

    def test_prepare_verifies_metadata_archive_manifest_and_recipe(self):
        pin, out = self.prepare()
        self.assertEqual(pin, self.pin)
        self.assertEqual(out.read_bytes(), Fixtures.archive)

    def test_unavailable_or_expired_artifact_falls_back(self):
        for label, api in (
                ("offline", {"raw": TRIAL["Unavailable"]("network offline")}),
                ("expired", {"artifact": artifact_doc(
                    Fixtures.archive, run=self.run_meta, **{"expired": True})})):
            with self.subTest(label=label):
                with self.assertRaisesRegex(TRIAL["Unavailable"], "offline|expired"):
                    self.prepare(**api)

    def test_recipe_mismatch_falls_back_but_invalid_manifest_or_tools_fail(self):
        recipe = dict(Fixtures.recipe)
        recipe["recipe"] = {**recipe["recipe"], "extra-input": "c" * 64}
        manifest = FROZEN["json_bytes"]({
            **recipe,
            "tools": {name: sha(payload) for name, payload in Fixtures.entries.items()
                      if name != "manifest.json"},
        })
        entries = {**Fixtures.entries, "manifest.json": manifest}
        archive = make_archive(entries)
        artifact = artifact_doc(archive, run=self.run_meta, manifest=manifest)
        pin = pin_for(artifact, run=self.run_meta, manifest=sha(manifest))
        with self.assertRaisesRegex(TRIAL["Unavailable"], "recipe does not match"):
            self.prepare(pin=json.dumps(pin), artifact=artifact, raw=archive)
        bad_entries = {**Fixtures.entries,
                       FROZEN["tool_names"](TARGET)[0]: b"altered tool"}
        bad_archive = make_archive(bad_entries)
        bad_artifact = artifact_doc(bad_archive, run=self.run_meta, manifest=Fixtures.manifest)
        bad_pin = pin_for(bad_artifact, run=self.run_meta, manifest=sha(Fixtures.manifest))
        with self.assertRaisesRegex(ValueError, "tool digest mismatch"):
            self.prepare(pin=json.dumps(bad_pin), artifact=bad_artifact, raw=bad_archive)
        wrong_target = {**Fixtures.recipe, "target": "macos-x86_64"}
        bad_manifest = FROZEN["json_bytes"]({**wrong_target, "tools": {
            name: sha(payload) for name, payload in Fixtures.entries.items()
            if name != "manifest.json"}})
        entries = {**Fixtures.entries, "manifest.json": bad_manifest}
        archive = make_archive(entries)
        artifact = artifact_doc(archive, run=self.run_meta, manifest=bad_manifest)
        pin = pin_for(artifact, run=self.run_meta, manifest=sha(bad_manifest))
        with self.assertRaisesRegex(ValueError, "target mismatch"):
            self.prepare(pin=json.dumps(pin), artifact=artifact, raw=archive)

    def test_provenance_contradictions_and_digest_changes_fail_closed(self):
        wrong_run = run_doc(event="pull_request")
        original_json, original_bytes = self.api()

        def wrong_run_json(endpoint):
            if endpoint.endswith(f"/runs/{self.run_meta['id']}"):
                return wrong_run
            return original_json(endpoint)

        with self.assertRaisesRegex(ValueError, "main push"):
            self.prepare(request_json=wrong_run_json, request_bytes=original_bytes)
        wrong_artifact = artifact_doc(Fixtures.archive, run=self.run_meta,
                                      **{"workflow_run": {
                                          **self.artifact["workflow_run"],
                                          "head_sha": "b" * 40}})
        with self.assertRaisesRegex(ValueError, "metadata mismatch"):
            self.prepare(artifact=wrong_artifact)
        with self.assertRaisesRegex(ValueError, "does not belong"):
            self.prepare(listing={"artifacts": []})
        with self.assertRaisesRegex(ValueError, "archive does not match"):
            tampered = Fixtures.archive[:-1] + bytes([Fixtures.archive[-1] ^ 1])
            self.prepare(raw=tampered)
        wrong_pin = {**self.pin, "manifest": "0" * 64}
        with self.assertRaisesRegex(ValueError, "manifest does not match"):
            self.prepare(pin=json.dumps(wrong_pin))
        wrong_revision = {**self.pin, "revision": "b" * 40}
        with self.assertRaisesRegex(ValueError, "revision"):
            self.prepare(pin=json.dumps(wrong_revision))
        wrong_target = {**self.pin, "target": "macos-x86_64"}
        with self.assertRaisesRegex(ValueError, "target mismatch"):
            self.prepare(pin=json.dumps(wrong_target))

    def test_fetch_cli_writes_ready_or_fallback_outputs_without_network(self):
        with tempfile.TemporaryDirectory(prefix="predecessor-cli-") as directory:
            out = Path(directory) / "outputs"
            archive = Path(directory) / "archive.zip"
            request_json, request_bytes = self.api()
            env = {"GITHUB_OUTPUT": str(out)}
            with mock.patch.dict(TRIAL["main"].__globals__, {
                    "gh_json": request_json, "gh_bytes": request_bytes,
                    "verify_checkout": lambda *_: None}), \
                    mock.patch.dict(os.environ, env, clear=False):
                code = TRIAL["main"](["--fetch", "--target", TARGET, "--base", BASE,
                                      "--pin", json.dumps(self.pin),
                                      "--source-root", str(ROOT),
                                      "--archive-out", str(archive)])
            self.assertEqual(code, 0)
            values = dict(line.split("=", 1) for line in out.read_text().splitlines())
            self.assertEqual(values["ready"], "true")
            self.assertEqual(values["manifest_sha256"], self.pin["manifest"])
            self.assertEqual(values["archive_path"], archive.resolve().as_posix())

            out.unlink()
            archive.unlink()

            def offline(endpoint):
                raise TRIAL["Unavailable"]("offline")

            with mock.patch.dict(TRIAL["main"].__globals__, {
                    "gh_json": offline, "gh_bytes": offline,
                    "verify_checkout": lambda *_: None}), \
                    mock.patch.dict(os.environ, env, clear=False):
                code = TRIAL["main"](["--fetch", "--target", TARGET, "--base", BASE,
                                      "--pin", json.dumps(self.pin),
                                      "--source-root", str(ROOT),
                                      "--archive-out", str(archive)])
            self.assertEqual(code, 0)
            values = dict(line.split("=", 1) for line in out.read_text().splitlines())
            self.assertEqual(values["ready"], "false")
            self.assertIn("offline", values["reason"])
            self.assertFalse(archive.exists())


class ScopeRoutingTests(unittest.TestCase):
    def setUp(self):
        Fixtures.prepare()
        self.scratch = tempfile.TemporaryDirectory(prefix="predecessor-route-")
        self.addCleanup(self.scratch.cleanup)
        self.work = Path(self.scratch.name)
        self.git("init", "-q")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        (self.work / "tools").mkdir()
        for name in ("ci_platforms.py", "ci_intel_anchor_pin.py", "ci_anchor_bundle.py"):
            shutil.copyfile(ROOT / "tools" / name, self.work / "tools" / name)
        (self.work / "compiler").mkdir()
        (self.work / "compiler/main.zcr").write_bytes(b"base\n")
        self.git("add", ".")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args, data=None):
        return subprocess.check_output(["git", *args], cwd=self.work, text=True,
                                       input=data).strip()

    def merge(self, path="compiler/main.zcr", data="change\n"):
        (self.work / path).parent.mkdir(parents=True, exist_ok=True)
        (self.work / path).write_text(data, encoding="ascii")
        self.git("add", path)
        tree = self.git("write-tree")
        head = self.git("commit-tree", tree, "-p", self.base, data="candidate")
        merge = self.git("commit-tree", tree, "-p", self.base, "-p", head, data="merge")
        self.git("reset", "--hard", self.base)
        return head, merge

    def invoke(self, base, head, merge, *, repo="1500105818", ref="main", event="pull_request",
               pins=None, notes=None, discover=None):
        out = self.work / "outputs"
        if out.exists():
            out.unlink()
        env = {**os.environ, "GITHUB_REPOSITORY_ID": repo, "CI_PR_BASE_REF": ref,
               "CI_PR_BASE_REPO_ID": repo, "GITHUB_EVENT_NAME": event}
        old = os.getcwd()
        try:
            os.chdir(self.work)
            searched = discover or (lambda base: (pins or {}, notes or {}))
            with mock.patch.dict(os.environ, env), mock.patch.dict(
                    TRIAL["scope_main"].__globals__, {"discover": searched}):
                code = TRIAL["scope_main"](mock.Mock(base=base, head=head, merge=merge,
                                                     actions_output=out))
        finally:
            os.chdir(old)
        self.assertEqual(code, 0)
        return out.read_text(encoding="ascii") if out.exists() else ""

    def test_scope_skips_discovery_for_bootstrap_critical_paths(self):
        head, merge = self.merge("rt/example.zcr", "runtime change\n")
        text = self.invoke(self.base, head, merge, discover=mock.Mock(
            side_effect=AssertionError("must not run")))
        lines = dict(line.split("=", 1) for line in text.splitlines())
        self.assertEqual(lines["pred_linux_x86_64"], "")
        self.assertIn("bootstrap-critical PR", lines["pred_note_linux_x86_64"])
        self.assertIn("bootstrap-critical PR", lines["pred_note_windows_x86_64"])

    def test_scope_discovers_for_unrelated_workflow_edit(self):
        head, merge = self.merge(".github/workflows/translation.yml", "workflow edit\n")
        searched = mock.Mock(return_value=({TARGET: {"revision": self.base}},
                                           {TARGET: "verified"}))
        text = self.invoke(self.base, head, merge, discover=searched)
        searched.assert_called_once_with(self.base)
        lines = dict(line.split("=", 1) for line in text.splitlines())
        self.assertEqual(json.loads(lines["pred_linux_x86_64"]),
                         {"revision": self.base})
        self.assertEqual(lines["pred_note_linux_x86_64"], "verified")

    def test_scope_emits_exact_base_pins_and_notes_only_for_trusted_pr(self):
        head, merge = self.merge()
        run = run_doc(base=self.base)
        artifact = artifact_doc(Fixtures.archive, run=run)
        pin = pin_for(artifact, run=run, base=self.base,
                      manifest=sha(Fixtures.manifest))
        text = self.invoke(self.base, head, merge,
                           pins={TARGET: pin},
                           notes={"linux-x86_64": "verified"})
        lines = dict(line.split("=", 1) for line in text.splitlines())
        self.assertEqual(json.loads(lines["pred_linux_x86_64"]), pin)
        self.assertEqual(lines["pred_note_linux_x86_64"], "verified")
        self.assertEqual(lines["pred_windows_x86_64"], "")
        self.assertEqual(lines["pred_note_macos_aarch64"], "trusted predecessor unavailable")
        self.assertEqual(self.invoke(self.base, head, merge, repo="2"), "")
        self.assertEqual(self.invoke(self.base, head, merge, ref="dev"), "")
        self.assertEqual(self.invoke(self.base, head, merge, event="push"), "")
        self.assertEqual(self.invoke(self.base, head, "f" * 40), "")


if __name__ == "__main__":
    unittest.main()
