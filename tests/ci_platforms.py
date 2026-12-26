"""Exercise CI routing through the real CLI and real Git merge trees."""
from pathlib import Path
import os
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

CLASSIFIER = Path(__file__).resolve().parents[1] / "tools/ci_platforms.py"
WORKFLOW = Path(__file__).resolve().parents[1] / ".github/workflows/ci.yml"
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

    def test_shared_windows_backend_runs_linux_and_windows(self):
        self.write("compiler/backend_windows.zcr", "edit")
        self.assertEqual(self.route(*self.merge(), install="receipt")[0], {"linux", "windows"})

    def test_unknown_path_overrides_native_only(self):
        self.write(LINUX, "edit")
        self.write("new-backend.zcr", "unknown")
        self.assertEqual(self.route(*self.merge())[0], ALL)

    def test_narrative_edits_skip_native_jobs(self):
        path = "docs/ci-phases.md"
        self.write(path, "original narrative")
        self.git("add", path)
        self.git("commit", "-qm", "tracked documentation")
        self.base = self.git("rev-parse", "HEAD")
        self.write(path, "updated narrative")
        head, merge = self.merge()
        selected, reason = self.route(head, merge, install="receipt")
        self.assertEqual(selected, set())
        self.assertIn("native checks not run", reason)
        self.assertEqual(self.route(head, merge, install="receipt",
                                    scope_vars={"CI_FORCE_COLD": "true"})[0], ALL)
        (self.root / "receipt.txt").unlink()
        self.write(path, "another narrative edit")
        self.write(LINUX, "native change")
        self.assertEqual(self.route(*self.merge())[0], {"linux"})
        (self.root / "receipt.txt").unlink()
        (self.root / path).unlink()
        self.assertEqual(self.route(*self.merge())[0], ALL)

    def test_unclassified_or_executable_documentation_stays_full(self):
        self.write("docs/quickstart.md", "example edit")
        self.assertEqual(self.route(*self.merge(), install="receipt")[0], ALL)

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
        self.assertEqual(self.route(head, merge, install="receipt")[0], {"linux"})
        for event in ("push", "workflow_dispatch", "pull_request_target"):
            self.route(head, merge, event=event)
        self.route(head, merge, scope_vars={"CI_PR_BASE_REF": "dev"})
        self.route(head, merge, scope_vars={"CI_PR_BASE_REPO_ID": "456"})
        self.route(head, merge, scope_vars={"GITHUB_REPOSITORY_ID": ""})
        self.route(merge, head)  # not a real ordered merge relative to base

    def test_install_admission_covers_source_lib_and_post_publish_cases(self):
        # Representative compiler and library changes plus the fixture,
        # acceptance and documentation edits that accompany them.
        for path in ("compiler/backend_windows.zcr", "compiler/owned_file.zcr", "lib/stdio.zcr",
                     "examples/file-copy.zcr", "tests/owned_file.py", "tests/core_acceptance.py",
                     "tests/fixtures/local-tcp.zcr", "spec/owned-file.md"):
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
        self.write("compiler/owned_file.zcr", "edit")
        head, merge = self.merge()
        self.assertEqual(self.route(head, merge, install="receipt")[0], {"linux"})
        self.assertEqual(self.cold, "skip")
        self.assertIn("normal PR", self.cold_reason)

    def test_bootstrap_critical_paths_require_cold_proof(self):
        for path in (".github/workflows/ci.yml", ".github/workflows/trusted-anchor.yml",
                     "bootstrap.lock", "bootstrap/x/PROVENANCE.md",
                     "seed/main.zcr", "cc/front/lexer.py", "asm0/lexer.py", "rt/zcr.zcr",
                     "ir/parser.py", "limits/parser.py", "compiler/limits.zcr",
                     "compiler/main_core.zcr", "compiler/opt.zcr", "compiler/dce.zcr",
                     "compiler/inline.zcr", "compiler/licm.zcr", "compiler/ind.zcr",
                     "compiler/cfg.zcr", "compiler/regalloc.zcr",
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

    def test_unrelated_workflows_select_all_but_do_not_force_cold_proof(self):
        for path in (".github/workflows/translation.yml",
                     ".github/workflows/intel-cross-aot.yml"):
            with self.subTest(path=path):
                self.write("compiler/backend_windows.zcr", "edit")
                self.write(path, "unrelated workflow edit")
                self.assertEqual(self.route(*self.merge())[0], ALL)
                self.assertEqual(self.cold, "skip")
                self.assertIn("normal PR", self.cold_reason)

    def test_stale_event_base_requires_normalized_main_merge_parent(self):
        # Main advanced with a bootstrap-critical workflow change after the PR
        # branch forked. The event base.sha stays stale, but the merge ref is
        # built on the newer main commit.
        self.write(".github/workflows/ci.yml", "newer main workflow")
        self.git("add", "--all")
        self.git("commit", "-qm", "newer main")
        newer_main = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "topic", self.base)
        self.write(LINUX, "edit")
        self.git("add", "--all")
        self.git("commit", "-qm", "candidate")
        head = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-b", "merged", newer_main)
        self.git("merge", "--no-ff", "-q", "-m", "PR merge", "topic")
        merge = self.git("rev-parse", "HEAD")
        # The stale event base itself still fails closed when directly checked.
        self.git("checkout", "--detach", "-q", self.base)
        platforms, error = self.route(head, merge, expected_base=self.base)
        self.assertEqual(platforms, ALL)
        self.assertIn("unverified PR diff", error)
        self.assertEqual(self.cold, "run")
        # Using the exact verified merge parent narrows to the PR's own diff.
        self.git("checkout", "--detach", "-q", newer_main)
        self.assertEqual(self.route(head, merge, expected_base=newer_main)[0], {"linux"})
        self.assertEqual(self.cold, "skip")
        self.assertIn("normal PR", self.cold_reason)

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


def workflow_step_script(name):
    lines = WORKFLOW.read_text(encoding="utf-8").splitlines()
    marker = f"- name: {name}"
    start = next(i for i, line in enumerate(lines) if line.strip() == marker)
    run = next(i for i in range(start + 1, len(lines))
               if lines[i].strip() == "run: |")
    indent = len(lines[run]) - len(lines[run].lstrip())
    block = []
    for line in lines[run + 1:]:
        stripped = line.lstrip()
        if stripped and len(line) - len(stripped) <= indent:
            break
        block.append(line)
    margin = min(len(line) - len(line.lstrip()) for line in block if line.strip())
    return "\n".join(line[margin:] if line.strip() else "" for line in block)


@unittest.skipUnless(sys.platform.startswith(("linux", "darwin")),
                     "POSIX bash workflow route step")
class WorkflowRouting(unittest.TestCase):
    def setUp(self):
        work = TemporaryDirectory(prefix="zincar-ci-workflow-")
        self.addCleanup(work.cleanup)
        self.scratch = Path(work.name)
        self.root = self.scratch / "origin"
        self.root.mkdir()
        self.git("init", "-q")
        self.git("config", "user.name", "CI boundary fixture")
        self.git("config", "user.email", "ci-fixture@example.invalid")
        self.git("config", "uploadpack.allowReachableSHA1InWant", "true")
        source = Path(__file__).resolve().parents[1]
        for name in ("ci_platforms.py", "ci_intel_anchor_pin.py", "ci_anchor_bundle.py",
                     "anchor_artifact.py", "anchor_audit.py", "bootstrap.py",
                     "ci-intel-anchor.json"):
            dest = self.root / "tools" / name
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source / "tools" / name, dest)
        for path, data in ((LINUX, "linux"), (MACOS, "macos"),
                           ("compiler/backend_windows.zcr", "shared backend"),
                           (".github/workflows/ci.yml", "workflow"),
                           (".github/workflows/trusted-anchor.yml", "anchor")):
            self.write(path, data)
        self.git("add", "--all")
        self.git("commit", "-qm", "base")
        self.base = self.git("rev-parse", "HEAD")
        self.dest = self.scratch / "routing"
        subprocess.run(["git", "clone", "--quiet", "--no-checkout", "--depth=1",
                        self.root.resolve().as_uri(), self.dest], check=True, timeout=30)
        sparse = ("tools/ci_platforms.py\n"
                  "tools/ci_intel_anchor_pin.py\n"
                  "tools/ci_anchor_bundle.py\n"
                  "tools/anchor_artifact.py\n"
                  "tools/anchor_audit.py\n"
                  "tools/bootstrap.py\n"
                  "tools/ci-intel-anchor.json\n")
        (self.dest / ".git/info/sparse-checkout").write_text(sparse, encoding="ascii")
        self.git("-C", str(self.dest), "config", "core.sparseCheckout", "true")
        self.git("-C", str(self.dest), "checkout", "--quiet", "--detach", self.base)
        self.bin_dir = self.scratch / "bin"
        self.bin_dir.mkdir()
        fake = self.bin_dir / "gh"
        fake.write_text(
            '#!/bin/sh\n'
            'case "$2" in\n'
            '  */compare/*) printf \'%s\\n\' "${FAKE_GH_COMPARE:-}" ;;\n'
            '  */workflows/trusted-anchor.yml/runs*) printf \'{"workflow_runs":[]}\\n\' ;;\n'
            '  *) printf \'{}\\n\' ;;\n'
            'esac\n', encoding="ascii")
        fake.chmod(0o755)
        self.script = workflow_step_script(
            "Compare the exact PR merge tree and resolve exact-base predecessors")

    def git(self, *args):
        return subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True,
                              text=True, timeout=30).stdout.strip()

    def write(self, name, data):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data, encoding="utf-8")

    def stale_merge(self, number):
        self.git("checkout", "-q", "-B", "newer-main", self.base)
        self.write(".github/workflows/ci.yml", "newer main workflow")
        self.git("add", "--all")
        self.git("commit", "-qm", "newer main")
        newer_main = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "-B", "topic", self.base)
        self.write(LINUX, "edit")
        self.git("add", "--all")
        self.git("commit", "-qm", "candidate")
        head = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "--detach", newer_main)
        self.git("merge", "--no-ff", "-q", "-m", "PR merge", "topic")
        merge = self.git("rev-parse", "HEAD")
        self.git("update-ref", f"refs/pull/{number}/merge", merge)
        self.git("checkout", "-q", "--detach", self.base)
        return newer_main, head, merge

    def run_route(self, number, pr_base, head, merge, compare):
        self.git("-C", str(self.dest), "checkout", "--quiet", "--detach", self.base)
        output = self.scratch / f"outputs-{number}"
        if output.exists():
            output.unlink()
        env = {
            **os.environ,
            "PATH": str(self.bin_dir) + os.pathsep + os.environ.get("PATH", ""),
            "GH_TOKEN": "fixture",
            # A synthetic PR must not inherit the real outer push event.
            "GITHUB_EVENT_NAME": "pull_request",
            "GITHUB_RUN_ID": "123",
            "GITHUB_RUN_ATTEMPT": "1",
            "GITHUB_REPOSITORY_ID": "1500105818",
            "GITHUB_REPOSITORY": "Schallophy/zincar",
            "PR_NUMBER": str(number),
            "PR_BASE": pr_base,
            "CI_PR_BASE_REF": "main",
            "CI_PR_BASE_REPO_ID": "1500105818",
            "PR_HEAD": head,
            "PR_MERGE": merge,
            "GITHUB_OUTPUT": str(output),
            "GITHUB_STEP_SUMMARY": str(self.scratch / f"summary-{number}"),
            "FAKE_GH_COMPARE": compare,
        }
        proc = subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", self.script],
            cwd=self.dest, env=env, capture_output=True, text=True, timeout=60)
        values = {}
        if output.exists():
            values = dict(line.split("=", 1)
                          for line in output.read_text(encoding="ascii").splitlines()
                          if "=" in line)
        return proc, values

    def test_stale_event_base_normalizes_to_verified_main_merge_parent(self):
        newer_main, head, merge = self.stale_merge(7)
        proc, values = self.run_route(7, self.base, head, merge, "ahead")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(values["base_sha"], newer_main)
        self.assertEqual(values["linux"], "run")
        for name in ("macos_arm64", "macos_x64", "windows"):
            self.assertEqual(values[name], "skip")
        self.assertEqual(values["cold"], "skip")
        self.assertIn("normal PR", values["cold_reason"])
        self.assertEqual(self.git("-C", str(self.dest), "rev-parse", "HEAD"), newer_main)
        self.assertIn("Using trusted main base", proc.stdout)
        summary = self.scratch / "summary-7"
        report = workflow_step_script("Report scheduled and skipped native checks")
        report_env = {
            **os.environ, "GITHUB_STEP_SUMMARY": str(summary),
            "ROUTE_OUTCOME": "success",
            "LINUX": values["linux"],
            "MACOS_ARM64": values["macos_arm64"],
            "MACOS_X64": values["macos_x64"],
            "WINDOWS": values["windows"],
            "COLD": values["cold"],
            "COLD_REASON": values["cold_reason"],
            "BASE_SHA": values["base_sha"],
            "BASE_NOTE": values["base_note"],
        }
        reported = subprocess.run(
            ["bash", "--noprofile", "--norc", "-e", "-o", "pipefail", "-c", report],
            cwd=self.dest, env=report_env, capture_output=True, text=True, timeout=30)
        self.assertEqual(reported.returncode, 0, reported.stdout + reported.stderr)
        summary_text = summary.read_text(encoding="utf-8")
        self.assertIn(f"Exact PR merge base: `{newer_main}`", summary_text)
        self.assertIn("Skipped (not run)", summary_text)

    def test_unverified_merge_parent_falls_back_cold(self):
        newer_main, head, merge = self.stale_merge(8)
        proc, values = self.run_route(8, self.base, head, merge, "")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(values["base_sha"], "")
        self.assertEqual(values["cold"], "run")
        self.assertEqual(values["intel_install"], "source")
        for name in ("linux", "macos_arm64", "macos_x64", "windows"):
            self.assertEqual(values[name], "run")
        self.assertEqual(self.git("-C", str(self.dest), "rev-parse", "HEAD"), self.base)
        self.assertIn("not verified on main", proc.stdout)

    def test_matching_event_base_keeps_base_without_compare_api(self):
        self.git("checkout", "-q", "-B", "topic", self.base)
        self.write(MACOS, "edit")
        self.git("add", "--all")
        self.git("commit", "-qm", "candidate")
        head = self.git("rev-parse", "HEAD")
        self.git("checkout", "-q", "--detach", self.base)
        self.git("merge", "--no-ff", "-q", "-m", "PR merge", "topic")
        merge = self.git("rev-parse", "HEAD")
        self.git("update-ref", "refs/pull/9/merge", merge)
        self.git("checkout", "-q", "--detach", self.base)
        proc, values = self.run_route(9, self.base, head, merge, "")
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
        self.assertEqual(values["base_sha"], self.base)
        self.assertEqual(values["macos_arm64"], "run")
        self.assertEqual(values["macos_x64"], "run")
        self.assertEqual(values["linux"], "skip")
        self.assertEqual(values["windows"], "skip")
        self.assertEqual(values["cold"], "skip")
        self.assertEqual(self.git("-C", str(self.dest), "rev-parse", "HEAD"), self.base)


@unittest.skipUnless(sys.platform.startswith(("linux", "darwin")),
                     "POSIX bash workflow route step")
class NativeRootRouting(unittest.TestCase):
    def select(self, *, historical=False, event="pull_request", cold="skip",
               pin="fixture-pin", base="a" * 40, base_ref="main",
               base_repo="1500105818", repo="1500105818"):
        script = workflow_step_script("Select fast predecessor candidate or layered cold proof")
        with TemporaryDirectory(prefix="zincar-native-route-") as tmp:
            root = Path(tmp)
            (root / "source").mkdir()
            if historical:
                (root / "source/bootstrap.lock").touch()
            out = root / "outputs"
            env = {**os.environ, "EVENT": event, "SCOPE_RESULT": "success",
                   "SCOPE_COLD": cold, "SCOPE_COLD_REASON": "fixture critical change",
                   "PR_BASE": base, "CI_TARGET": "linux-x86_64",
                   "CI_PR_BASE_REF": base_ref, "CI_PR_BASE_REPO_ID": base_repo,
                   "GITHUB_REPOSITORY_ID": repo,
                   "PRED_LINUX": pin, "NOTE_LINUX": "fixture missing",
                   "GITHUB_OUTPUT": str(out)}
            subprocess.run(["bash", "-c", script], cwd=root, env=env, check=True)
            return dict(line.split("=", 1) for line in out.read_text().splitlines())

    def test_exact_base_candidate_is_independent_of_historical_lock(self):
        for historical in (True, False):
            route = self.select(historical=historical)
            self.assertEqual(route["native_root"], str(not historical).lower())
            self.assertEqual(route["fast_candidate"], "true")
            self.assertEqual(route["cold"], "false")

    def test_native_root_still_requires_cold_on_critical_or_unavailable_inputs(self):
        for changes in ({"cold": "run"}, {"base": ""},
                        {"base_ref": "topic"}, {"base_repo": "1"}, {"repo": "1"},
                        {"event": "push"}, {"event": "workflow_dispatch"}):
            route = self.select(**changes)
            self.assertEqual(route["native_root"], "true")
            self.assertEqual(route["fast_candidate"], "false")
            self.assertEqual(route["cold"], "true")

        # An absent initial pin is now eligible for a single exact-base retry.
        # It is not a fast result until the unchanged verifier reports ready.
        route = self.select(pin="")
        self.assertEqual(route["native_root"], "true")
        self.assertEqual(route["fast_candidate"], "true")
        self.assertIn("retrying exact-base predecessor discovery", route["reason"])
        script = workflow_step_script("Select verified fast predecessor or cold fallback")
        with TemporaryDirectory(prefix="zincar-native-route-") as tmp:
            root = Path(tmp)
            out = root / "outputs"
            summary = root / "summary"
            env = {**os.environ, "CI_TARGET": "linux-x86_64",
                   "FAST_CANDIDATE": "true", "TRUSTED_BASE": "true",
                   "TRUSTED_BASE_REASON": "", "FETCH_READY": "false",
                   "FETCH_REASON": "exact-base predecessor remains unavailable after native-runner retry",
                   "FETCH_RUN": "", "FETCH_ARTIFACT": "", "FETCH_REVISION": "",
                   "ROUTE_REASON": route["reason"], "GITHUB_OUTPUT": str(out),
                   "GITHUB_STEP_SUMMARY": str(summary)}
            subprocess.run(["bash", "-c", script], cwd=root, env=env, check=True)
            decision = dict(line.split("=", 1) for line in out.read_text().splitlines())
            self.assertEqual(decision["mode"], "cold")
            self.assertIn("remains unavailable", decision["reason"])


def run_parallel(jobs):
    """Run the discovered independent Git fixtures in separate processes."""
    from concurrent.futures import ThreadPoolExecutor

    def cases(suite):
        for item in suite:
            if isinstance(item, unittest.TestSuite):
                yield from cases(item)
            else:
                yield item.id().removeprefix("__main__.")

    names = list(cases(unittest.defaultTestLoader.loadTestsFromModule(sys.modules[__name__])))
    if not names or len(names) != len(set(names)):
        raise RuntimeError("routing test discovery is empty or ambiguous")

    def run(name):
        return subprocess.run([sys.executable, "-I", "-B", __file__, "-v", name],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                              text=True)

    failed = False
    with ThreadPoolExecutor(max_workers=jobs) as workers:
        for name, result in zip(names, workers.map(run, names)):
            print(f"--- Routing test {name} (exit {result.returncode}) ---", flush=True)
            print(result.stdout, end="", flush=True)
            failed |= result.returncode != 0
    print(f"Routing: {len(names)} discovered cases executed", flush=True)
    return int(failed)


if __name__ == "__main__":
    if len(sys.argv) == 3 and sys.argv[1] == "--jobs":
        jobs = int(sys.argv[2])
        if jobs < 1:
            raise SystemExit("--jobs must be positive")
        raise SystemExit(run_parallel(jobs))
    unittest.main()
