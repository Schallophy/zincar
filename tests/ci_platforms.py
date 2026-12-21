"""Exercise CI routing through the real CLI and real Git merge trees."""
from pathlib import Path
import os
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

CLASSIFIER = Path(__file__).resolve().parents[1] / "tools/ci_platforms.py"
ALL = {"linux", "macos_arm64", "macos_x64", "windows"}
LINUX = "tests/jit_linux.py"
MACOS = "tests/macho_asm_compat.py"
M1 = "tools/jit_runner.c"
INTEL = "tests/fixtures/macho-intel/seed-abi.zcr"
WINDOWS = "tools/jit_windows.c"
LINE_READER = "tests/fixtures/line-reader.zcr"
GROW_FAULT = "tests/fixtures/growing-line-fault.zcr"


class Routing(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory(prefix="zincar-ci-scope-")
        self.addCleanup(work.cleanup)
        self.root = Path(work.name)
        self.git("init", "-q")
        self.git("config", "user.name", "CI boundary fixture")
        self.git("config", "user.email", "ci-fixture@example.invalid")
        for path, data in ((LINUX, "linux"), (MACOS, "macos"), (M1, "Apple Silicon"), (INTEL, "Intel"), (WINDOWS, "windows"),
                           (LINE_READER, "line reader"), (GROW_FAULT, "grow fault"),
                           ("compiler/backend_windows.zcr", "shared backend"),
                           ("bootstrap.lock", "frozen"), (".github/workflows/ci.yml", "workflow")):
            self.write(path, data)
        self.git("add", "--all")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True,
                              text=True, timeout=30).stdout.strip()

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")

    def merge(self):
        self.git("add", "--all")
        self.git("commit", "--allow-empty", "-qm", "candidate")
        head = self.git("rev-parse", "HEAD")
        tree = self.git("rev-parse", "HEAD^{tree}")
        merge = self.git("commit-tree", tree, "-p", self.base, "-p", head, "-m", "PR merge")
        self.git("checkout", "--detach", "-q", self.base)
        return head, merge

    def route(self, head, merge, event="pull_request", expected_base=None, cwd=None,
              install="source", scope_vars=None):
        path = (cwd or self.root) / "receipt.txt"
        if path.exists():
            path.unlink()
        reply = subprocess.run(
            [sys.executable, "-I", "-B", CLASSIFIER, "--event", event, "--base",
             expected_base or self.base, "--head", head, "--merge", merge,
             "--actions-output", path],
            cwd=cwd or self.root, check=True, capture_output=True, text=True, timeout=45,
            env={**os.environ, "CI_PR_BASE_REF": "main", "CI_PR_BASE_REPO_ID": "123",
                 "GITHUB_REPOSITORY_ID": "123", **(scope_vars or {})},
        )
        statuses = dict(line.split("=", 1) for line in path.read_text().splitlines())
        self.assertEqual(statuses.pop("intel_install"), install)
        self.cold = statuses.pop("cold")
        self.cold_reason = statuses.pop("cold_reason")
        self.assertIn(self.cold, {"run", "skip"})
        self.assertTrue(self.cold_reason)
        self.assertTrue(self.cold_reason.isascii())
        self.assertEqual(statuses.keys(), ALL)
        self.assertTrue(all(value in {"run", "skip"} for value in statuses.values()))
        return {key for key, value in statuses.items() if value == "run"}, reply.stderr

    def test_one_linux_native_file(self):
        self.write(LINUX, "edit")
        self.assertEqual(self.route(*self.merge())[0], {"linux"})

    def test_one_macos_native_file(self):
        self.write(MACOS, "edit")
        self.assertEqual(self.route(*self.merge())[0], {"macos_arm64", "macos_x64"})

    def test_apple_silicon_runner_is_exclusive(self):
        self.write(M1, "edit")
        self.assertEqual(self.route(*self.merge())[0], {"macos_arm64"})

    def test_native_intel_seed_fixture_is_exclusive(self):
        self.write(INTEL, "edit")
        self.assertEqual(self.route(*self.merge())[0], {"macos_x64"})

    def test_macos_and_windows_run_both_macos_architectures(self):
        self.write(MACOS, "edit")
        self.write(WINDOWS, "edit")
        self.assertEqual(self.route(*self.merge())[0], {"macos_arm64", "macos_x64", "windows"})

    def test_one_windows_native_file(self):
        self.write(WINDOWS, "edit")
        self.assertEqual(self.route(*self.merge())[0], {"windows"})

    def test_cross_platform_rename_and_delete(self):
        # Git detects this pure rename. The classifier counts both owners
        # regardless of rename detection or similarity thresholds.
        (self.root / MACOS).rename(self.root / "tests/jit_windows.py")
        self.assertEqual(self.route(*self.merge())[0], {"macos_arm64", "macos_x64", "windows"})

    def test_delete_platform_only(self):
        (self.root / WINDOWS).unlink()
        self.assertEqual(self.route(*self.merge())[0], {"windows"})

    def test_simultaneous_files_union(self):
        self.write(WINDOWS, "edit")
        self.write(LINUX, "edit")
        self.assertEqual(self.route(*self.merge())[0], {"linux", "windows"})

    def test_platform_name_in_shared_compiler_does_not_narrow(self):
        self.write("compiler/backend_windows.zcr", "edit")
        self.assertEqual(self.route(*self.merge(), install="receipt")[0], ALL)

    def test_unknown_path_overrides_native_only(self):
        self.write(LINUX, "edit")
        self.write("new-backend.zcr", "unknown")
        self.assertEqual(self.route(*self.merge())[0], ALL)

    def test_workflow_and_frozen_changes_force_all(self):
        for path in (".github/workflows/ci.yml", "tools/ci_platforms.py", "bootstrap.lock",
                     "seed/main.zcr", "cc/front/lexer.py", "tests/bootstrap.zcr"):
            with self.subTest(path=path):
                self.write(WINDOWS, "edit")
                self.write(path, "edit")
                self.assertEqual(self.route(*self.merge())[0], ALL)

    def test_anchor_pilot_paths_with_native_changes_run_all(self):
        for path in ("tools/anchor_artifact.py", "tests/anchor_artifact.py",
                     "tests/anchor_artifact_native.py"):
            with self.subTest(path=path):
                self.write(INTEL, "edit")
                self.write(path, "pilot change")
                self.assertEqual(self.route(*self.merge())[0], ALL)

    def test_bad_or_moved_merge_and_diff_failure_force_all(self):
        self.write(WINDOWS, "edit")
        head, merge = self.merge()
        for args in ((head, "f" * 40), (head, head), (self.base, merge)):
            with self.subTest(args=args):
                platforms, error = self.route(*args)
                self.assertEqual(platforms, ALL)
                self.assertIn("unverified PR diff", error)
        self.assertEqual(self.route(head, merge, expected_base=head)[0], ALL)
        # Real git diff failure after validating a correctly ordered merge.
        missing = self.git("rev-parse", f"{merge}^{{tree}}")
        (self.root / ".git/objects" / missing[:2] / missing[2:]).unlink()
        platforms, error = self.route(head, merge)
        self.assertEqual(platforms, ALL)
        self.assertIn("unverified PR diff", error)

    def test_push_manual_and_empty_pr_force_all(self):
        self.write(WINDOWS, "edit")
        head, merge = self.merge()
        for event in ("push", "workflow_dispatch", "pull_request_target"):
            self.assertEqual(self.route(head, merge, event=event)[0], ALL)
        self.assertEqual(self.route(*self.merge())[0], ALL)

    def test_install_admission_exact_existing_fixture_edit(self):
        self.write(LINE_READER, "edit")
        self.write(GROW_FAULT, "edit")
        head, merge = self.merge()
        self.assertEqual(self.route(head, merge, install="receipt")[0], ALL)
        for event in ("push", "workflow_dispatch", "pull_request_target"):
            self.route(head, merge, event=event)
        self.route(head, merge, scope_vars={"CI_PR_BASE_REF": "dev"})
        self.route(head, merge, scope_vars={"CI_PR_BASE_REPO_ID": "456"})
        self.route(head, merge, scope_vars={"GITHUB_REPOSITORY_ID": ""})
        self.route(merge, head)  # not a real ordered merge relative to base

    def test_install_admission_covers_source_lib_and_post_publish_cases(self):
        # Representative compiler and library changes plus the golden,
        # acceptance and documentation edits that accompany them.
        for path in ("compiler/backend_windows.zcr", "compiler/owned_file.zcr", "lib/stdio.zcr",
                     "examples/file-copy.zcr", "tests/owned_file.py", "tests/core_acceptance.py",
                     "tests/golden/lex/tokens/codegen.zcr.tokens", "spec/owned-file.md"):
            self.write(path, "updated/current source or downstream check")
        self.assertEqual(self.route(*self.merge(), install="receipt")[0], ALL)

    def test_install_admission_never_extends_protected_runtime_or_recipe_class(self):
        for path in ("compiler/limits.zcr", "lib/source.zcr", "lib/sha256.zcr",
                     "tests/fixtures/macho-intel/seed-abi.zcr", "lib/stdio.py",
                     "tests/bootstrap_token_anchor.py", "tests/jit_macos_intel.py",
                     "experiments/new-unknown/tool.zcr", "rt/.hidden.zcr"):
            with self.subTest(path=path):
                self.write("compiler/backend_windows.zcr", "updated source")
                self.write(path, "must remain down the normal source installer")
                self.route(*self.merge())

    def test_install_admission_declines_risky_mixed_or_unknown_paths(self):
        for path in (".github/workflows/ci.yml", "tools/ci_platforms.py",
                     "tools/bootstrap.py", "cc/front/lexer.py", "tools/jit_tools.py",
                     "tests/ci_intel_reuse.py", "bootstrap.lock", "seed/main.zcr",
                     "tests/fixtures/nearly-the-same.py"):
            with self.subTest(path=path):
                self.write(LINE_READER, "edit")
                self.write(path, "other edit")
                self.route(*self.merge())

    def test_install_admission_declines_link_executable_delete_rename_and_untracked(self):
        reader = self.root / LINE_READER
        reader.unlink()
        reader.symlink_to(self.root / GROW_FAULT)
        self.route(*self.merge())
        reader.chmod(0o755)
        self.route(*self.merge())
        reader.unlink()
        self.route(*self.merge())
        reader.rename(self.root / "tests/fixtures/new-name.zcr")
        self.route(*self.merge())
        head, merge = self.merge()  # empty tested merge
        self.write("tests/fixtures/untracked.zcr", "not part of verified merge")
        self.route(head, merge)

    def test_normal_source_pr_uses_fast_candidate_not_cold(self):
        self.write("compiler/backend_windows.zcr", "edit")
        head, merge = self.merge()
        self.assertEqual(self.route(head, merge, install="receipt")[0], ALL)
        self.assertEqual(self.cold, "skip")
        self.assertIn("normal PR", self.cold_reason)

    def test_bootstrap_critical_paths_require_cold_proof(self):
        for path in (".github/workflows/ci.yml", "bootstrap.lock", "bootstrap/x/PROVENANCE.md",
                     "seed/main.zcr", "cc/front/lexer.py", "asm0/lexer.py", "rt/zcr.zcr",
                     "ir/parser.py", "limits/parser.py", "compiler/limits.zcr",
                     "examples/hello.zcr", "bin/zincar", "zincarc", "tools/bootstrap.py",
                     "tools/bootstrap_seed.json", "tools/anchor_artifact.py",
                     "tools/tool_policy.py", "tools/ci_platforms.py",
                     "tools/ci_intel_anchor_pin.py", "tools/ci_fast_posix.py",
                     "tools/ci-intel-anchor.json",
                     "tools/capacity_gate.py", "tools/windows_cold.py",
                     "tools/windows_bridge.cas", "tests/bootstrap.zcr",
                     "tests/bootstrap_token_anchor.py", "tests/anchor_artifact.py",
                     "tests/ci_intel_reuse.py", "tests/windows_install.py"):
            with self.subTest(path=path):
                self.write("compiler/backend_windows.zcr", "edit")
                self.write(path, "critical")
                self.route(*self.merge())
                self.assertEqual(self.cold, "run")
                self.assertIn("bootstrap-critical path", self.cold_reason)

    def test_non_pr_unverified_and_forced_requests_run_cold_proof(self):
        self.write("compiler/backend_windows.zcr", "edit")
        head, merge = self.merge()
        for event in ("push", "schedule", "workflow_dispatch"):
            self.route(head, merge, event=event)
            self.assertEqual(self.cold, "run")
            self.assertIn("non-PR", self.cold_reason)
        bad_head, bad_merge = head, "f" * 40
        self.route(bad_head, bad_merge)
        self.assertEqual(self.cold, "run")
        self.assertIn("unverified PR diff", self.cold_reason)
        self.route(head, merge, install="receipt", scope_vars={"CI_FORCE_COLD": "true"})
        self.assertEqual(self.cold, "run")
        self.assertIn("requested", self.cold_reason)

    def test_shallow_ref_fetch(self):
        self.write(LINUX, "edit")
        head, merge = self.merge()
        self.git("update-ref", "refs/pull/1/merge", merge)
        with TemporaryDirectory(prefix="zincar-ci-shallow-") as tmp:
            dest = Path(tmp) / "routing"
            subprocess.run(["git", "clone", "--quiet", "--no-checkout", "--depth=1",
                            self.root.resolve().as_uri(), dest], check=True, timeout=30)
            for args in (("checkout", "--quiet", "--detach", self.base),
                         ("fetch", "--quiet", "--depth=1", "origin", "refs/pull/1/merge")):
                subprocess.run(["git", *args], cwd=dest, check=True, timeout=30)
            self.assertEqual(self.route(head, merge, cwd=dest)[0], {"linux"})


if __name__ == "__main__":
    unittest.main()
