"""Portable exact PR routing and immutable artifact protocol tests."""
import copy
from io import BytesIO
import json
from pathlib import Path
import runpy
import stat
import subprocess
import tempfile
import unittest
from zipfile import ZipFile, ZipInfo

PILOT = runpy.run_path(str(Path(__file__).with_name("ci_windows_actual_pr.py")))
SNAP = PILOT["SNAP"]
A, D = "a" * 40, "0" * 64
REPO = PILOT["REPO_ID"]
AUTH = dict(base=A, run=41, attempt=1, artifact=57, manifest=D)
TOOLS = dict(compiler=b"compiler", assembler=b"assembler", runner=b"runner")


class Artifact(unittest.TestCase):
    def setUp(self):
        self.run = dict(id=41, run_attempt=1, head_sha=A, head_branch="main",
                        repository={"id": REPO}, head_repository={"id": REPO},
                        path=PILOT["PRODUCER"], event="workflow_dispatch",
                        status="completed", conclusion="success")
        self.meta = dict(id=57, name=f"zincar-windows-x64-{A}", expired=False, size_in_bytes=1000,
                         workflow_run=dict(id=41, head_sha=A, repository_id=REPO))
        self.manifest = SNAP["canonical"](dict(
            format="zincar-exact-main-windows-tools-v1", base=A, target=PILOT["TARGET"], closure=D,
            role="approved-current-three-tools", tools={k: SNAP["digest"](v) for k, v in TOOLS.items()}))
        self.auth = dict(AUTH, manifest=SNAP["digest"](self.manifest))
        self.calls = []
        self.blob = self.archive(**TOOLS)

    def archive(self, **members):
        stream = BytesIO()
        with ZipFile(stream, "w") as zipped:
            for name, data in members.items():
                zipped.writestr(name, data)
            zipped.writestr("manifest.json", self.manifest)
        return stream.getvalue()

    def api(self, endpoint):
        self.calls.append(endpoint)
        if endpoint == "actions/runs/41":
            return json.dumps(self.run).encode()
        if endpoint == "actions/artifacts/57":
            return json.dumps(self.meta).encode()
        if endpoint == "actions/artifacts/57/zip":
            return self.blob
        raise AssertionError(endpoint)

    def test_exact_producer_and_three_tools(self):
        self.assertEqual(PILOT["artifact"](self.api, self.auth, D), TOOLS)

    def test_expired_artifact_is_fallback_not_success(self):
        self.meta["expired"] = True
        self.assertIsNone(PILOT["artifact"](self.api, self.auth, D))
        self.assertEqual(self.calls, ["actions/runs/41", "actions/artifacts/57"])

    def test_unapproved_origin_and_attempt_are_never_downloaded(self):
        original = copy.copy(self.run)
        for field, value in (("head_branch", "some-branch"), ("head_sha", "f"*40),
                             ("event", "pull_request"), ("run_attempt", 2),
                             ("conclusion", "failure"), ("head_repository", {"id": 1}),
                             ("path", ".github/workflows/unreviewed.yml")):
            with self.subTest(field=field):
                self.run = {**original, field: value}
                self.calls.clear()
                with self.assertRaises(ValueError):
                    PILOT["artifact"](self.api, self.auth, D)
                self.assertEqual(self.calls, ["actions/runs/41"])

    def test_bad_artifact_owner_is_never_downloaded(self):
        self.meta["workflow_run"]["id"] = 42
        with self.assertRaises(ValueError):
            PILOT["artifact"](self.api, self.auth, D)
        self.assertNotIn("actions/artifacts/57/zip", self.calls)

    def test_byte_corruption_and_traversal_fail(self):
        for blob in (self.archive(**dict(TOOLS, runner=b"wrong")),
                     self.archive(**{**TOOLS, "../bad": b"x"})):
            with self.assertRaises(ValueError):
                PILOT["unpack"](blob, self.auth, D)

    def test_link_member_and_wrong_independent_pin_fail(self):
        stream = BytesIO()
        with ZipFile(stream, "w") as zipped:
            member = ZipInfo("runner")
            member.create_system = 3
            member.external_attr = (stat.S_IFLNK | 0o777) << 16
            zipped.writestr(member, b"runner")
            zipped.writestr("assembler", b"assembler")
            zipped.writestr("compiler", b"compiler")
            zipped.writestr("manifest.json", self.manifest)
        with self.assertRaises(ValueError):
            PILOT["unpack"](stream.getvalue(), self.auth, D)
        with self.assertRaises(ValueError):
            PILOT["unpack"](self.blob, dict(self.auth, manifest="f"*64), D)


class RealGit(unittest.TestCase):
    def trial(self, changed, approval=None, which="main"):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp)

            def git(*args):
                cmd = ["git", "-C", str(repo), "-c", "user.name=Pilot Test",
                       "-c", "user.email=pilot@example.invalid", "-c", "commit.gpgsign=false",
                       "-c", "core.autocrlf=false", *args]
                return subprocess.check_output(cmd, stderr=subprocess.STDOUT).decode().strip()

            git("init", "-b", "main")
            for name in ("docs/example.md", "compiler/main.zcr"):
                path = repo / name
                path.parent.mkdir(exist_ok=True)
                path.write_bytes(b"original")
            git("add", ".")
            git("commit", "-m", "base")
            base = git("rev-parse", "HEAD")
            git("switch", "-c", "candidate")
            path = repo / changed
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b"changed")
            git("add", ".")
            git("commit", "-m", "candidate")
            head = git("rev-parse", "HEAD")
            git("switch", "main")
            git("merge", "--no-ff", "candidate", "-m", "merge candidate")
            merge = git("rev-parse", "HEAD")
            fork = dict(sha=head, ref=PILOT["BRANCH_PREFIX"]+"test", repo={"id": REPO})
            event = {"pull_request": {"base": dict(sha=base, ref="main", repo={"id": REPO}), "head": fork}}
            if approval == "approved":
                approval = json.dumps(dict(AUTH, base=base))
            return PILOT["plan"](repo, event, merge if which == "main" else head, approval or "", REPO)[1:3]

    def test_docs_and_compiler_require_current_approval(self):
        self.assertEqual(self.trial("docs/example.md"), ("full", "no-approved-main-snapshot"))
        self.assertEqual(self.trial("docs/example.md", json.dumps(AUTH)),
                         ("full", "approval-is-for-a-different-main"))
        self.assertEqual(self.trial("docs/example.md", "approved")[0], "direct")
        self.assertEqual(self.trial("compiler/main.zcr", "approved")[0], "rebuild")

    def test_risky_files_remain_full(self):
        for file in (".github/workflows/new.yml", "tests/fixtures/changed.zcr", "tools/bootstrap.py"):
            with self.subTest(file=file):
                self.assertEqual(self.trial(file, "approved")[0], "full")

    def test_invalid_merge_and_approval_fail(self):
        with self.assertRaises(ValueError):
            self.trial("docs/example.md", "approved", which="candidate")
        with self.assertRaises(ValueError):
            self.trial("docs/example.md", "{}")


if __name__ == "__main__":
    unittest.main(verbosity=2)
