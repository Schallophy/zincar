"""Exercise protected-base Intel pin admission using real Git merge trees."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class TestRouting(unittest.TestCase):
    def run_case(self, path, *, pinned=True, same_repo=True):
        with tempfile.TemporaryDirectory(prefix="intel-pin-test-") as scratch:
            work = Path(scratch)
            env = {**os.environ, "GIT_AUTHOR_NAME": "Fixture", "GIT_AUTHOR_EMAIL": "fixture@example.invalid",
                   "GIT_COMMITTER_NAME": "Fixture", "GIT_COMMITTER_EMAIL": "fixture@example.invalid",
                   "GITHUB_REPOSITORY_ID": "1500105818", "CI_PR_BASE_REPO_ID": "1500105818" if same_repo else "1",
                   "CI_PR_BASE_REF": "main"}

            def git(*args, data=None):
                return subprocess.check_output(["git", *args], cwd=work,
                                               env=env, text=True, input=data).strip()

            git("init", "-q")
            (work / "tools").mkdir()
            for name in ("ci_platforms.py", "ci_intel_anchor_pin.py"):
                shutil.copyfile(ROOT / "tools" / name, work / "tools" / name)
            if pinned:
                shutil.copyfile(ROOT / "tools/ci-intel-anchor.json", work / "tools/ci-intel-anchor.json")
            git("add", ".")
            git("commit", "-qm", "base")
            base = git("rev-parse", "HEAD")
            (work / path).parent.mkdir(parents=True, exist_ok=True)
            (work / path).write_text("synthetic change\n", encoding="ascii")
            git("add", path)
            tree = git("write-tree")
            head = git("commit-tree", tree, "-p", base, data="candidate")
            merge = git("commit-tree", tree, "-p", base, "-p", head, data="verified merge")
            git("reset", "--hard", base)
            out = work / "output"
            subprocess.run([sys.executable, "-I", "-B", "tools/ci_intel_anchor_pin.py", "--base", base,
                            "--head", head, "--merge", merge, "--actions-output", str(out)],
                           cwd=work, env=env, check=True)
            return out.read_text(encoding="ascii") if out.exists() else ""

    def test_eligible_uses_trusted_base(self):
        trusted = json.loads((ROOT / "tools/ci-intel-anchor.json").read_text(encoding="ascii"))
        output = self.run_case("docs/usage.md").splitlines()
        self.assertCountEqual(output, [f"intel_{key}={value}" for key, value in trusted.items()])

    def test_missing_pin_and_other_repository_need_source(self):
        self.assertEqual("", self.run_case("docs/usage.md", pinned=False))
        self.assertEqual("", self.run_case("docs/usage.md", same_repo=False))

    def test_recipe_and_candidate_selected_pin_need_source(self):
        for path in ("rt/example.zcr", "examples/hello.zcr", "tools/ci-intel-anchor.json",
                     "tools/ci_fast_posix.py", ".github/workflows/ci.yml"):
            with self.subTest(path=path):
                self.assertEqual("", self.run_case(path))


if __name__ == "__main__":
    unittest.main()
