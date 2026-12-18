"""Test authorization and fail-closed behavior without running artifact bytes."""
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MODE = runpy.run_path(str(ROOT / "tools/anchor_artifact.py"))
BOOTSTRAP = runpy.run_path(str(ROOT / "tools/bootstrap.py"))
TARGET = "linux-x86_64"
SOURCE = {"format": MODE["ARTIFACT_FORMAT"], "target": TARGET,
          "chain": [{"name": "sample"}], "recipe": {"input": "hash"}}
NAMES = MODE["tool_names"](TARGET)


class ArtifactTests(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.artifact = self.root / "candidate"
        self.artifact.mkdir()
        self.payload = {name: name.encode() for name in NAMES}
        for name, value in self.payload.items():
            (self.artifact / name).write_bytes(value)
        self.manifest = self.artifact / "manifest.json"
        self.manifest.write_bytes(MODE["json_bytes"]({
            **SOURCE, "tools": {name: MODE["sha"](value) for name, value in self.payload.items()},
        }))
        self.pin = MODE["sha"](self.manifest.read_bytes())

    def accept(self, source=SOURCE, pin=None):
        return MODE["metadata"](self.artifact, TARGET, source, pin or self.pin)

    def test_verified_bytes_copied_by_value(self):
        verified = self.accept()
        (self.artifact / NAMES[0]).write_bytes(b"replacement")
        self.assertEqual(verified, self.payload)

    def test_manifest_pin_from_elsewhere_is_required(self):
        wrong_pin = "0" * 64
        with self.assertRaisesRegex(ValueError, "trusted pin"):
            self.accept(pin=wrong_pin)
        with self.assertRaisesRegex(ValueError, "trusted pin"):
            self.manifest.write_bytes(self.manifest.read_bytes() + b" ")
            self.accept()

    def test_valid_manifest_cannot_authorize_other_source_or_target(self):
        for change in ({"format": "zincar-frozen-anchor-v1"},
                       {"recipe": {"input": "changed"}},
                       {"target": "windows-x86_64"},
                       {"chain": [{"name": "other"}]}):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "recipe, target"):
                self.accept({**SOURCE, **change})

    def test_wrong_bytes_or_inventory_rejected(self):
        tool = self.artifact / NAMES[1]
        tool.write_bytes(b"unknown tool")
        with self.assertRaisesRegex(ValueError, "tool digest"):
            self.accept()
        tool.unlink()
        with self.assertRaisesRegex(ValueError, "file inventory"):
            self.accept()
        tool.write_bytes(self.payload[NAMES[1]])
        (self.artifact / "replacement.exe").write_bytes(b"extra")
        with self.assertRaisesRegex(ValueError, "file inventory"):
            self.accept()

    def test_symlink_same_bytes_is_not_accepted(self):
        tool = self.artifact / NAMES[0]
        same = self.root / "outside"
        tool.rename(same)
        try:
            tool.symlink_to(same)
        except (NotImplementedError, OSError):
            self.skipTest("symlinks unavailable")
        with self.assertRaisesRegex(ValueError, "regular artifact entry"):
            self.accept()
        alias = self.root / "alias"
        alias.symlink_to(self.artifact, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "regular artifact entry"):
            MODE["metadata"](alias, TARGET, SOURCE, self.pin)

    def test_current_pair_is_published_together_or_not_at_all(self):
        receipt = self.root / "receipt"
        receipt.mkdir()
        (receipt / "compiler").write_bytes(b"new compiler")
        result = self.root / "current"
        with self.assertRaises(FileNotFoundError):
            MODE["finish_current"](receipt, result)
        self.assertFalse(result.exists())
        (receipt / "assembler").write_bytes(b"new assembler")
        MODE["finish_current"](receipt, result)
        self.assertEqual({p.name: p.read_bytes() for p in result.iterdir()},
                         {"compiler": b"new compiler", "assembler": b"new assembler"})
        (receipt / "compiler").write_bytes(b"different")
        with self.assertRaises(FileExistsError):
            MODE["finish_current"](receipt, result)
        self.assertEqual((result / "compiler").read_bytes(), b"new compiler")

    def test_missing_artifact_exports_only_successful_cold_pair(self):
        result = self.root / "current"

        def cold(sources, target, *, result):
            self.assertEqual((sources, target), (ROOT, TARGET))
            self.assertTrue(result.is_dir())
            (result / "compiler").write_bytes(b"compiler")
            (result / "assembler").write_bytes(b"assembler")
            return 0

        method = MODE["verify"]
        with mock.patch.dict(method.__globals__, {"cold": mock.Mock(return_value=1)}):
            self.assertEqual(method(self.root / "missing", ROOT, TARGET, self.pin, False,
                                    result=result), 1)
        self.assertFalse(result.exists())
        with mock.patch.dict(method.__globals__, {"cold": cold}):
            self.assertEqual(method(self.root / "missing", ROOT, TARGET, self.pin, False,
                                    result=result), 0)
        self.assertEqual((result / "compiler").read_bytes(), b"compiler")
        self.assertEqual((result / "assembler").read_bytes(), b"assembler")

    def test_only_missing_artifact_falls_back(self):
        method = MODE["verify"]
        with mock.patch.dict(method.__globals__, {
            "cold": mock.Mock(return_value=0), "stage": mock.Mock(return_value=SOURCE),
            "invoke_worker": mock.Mock(side_effect=AssertionError("must never execute")),
        }):
            cold = method.__globals__["cold"]
            missing = self.root / "missing"
            self.assertEqual(method(missing, ROOT, TARGET, self.pin, False), 0)
            cold.assert_called_once_with(ROOT, TARGET)
            cold.reset_mock()
            self.manifest.write_bytes(b"replaced")
            with self.assertRaisesRegex(ValueError, "trusted pin"):
                method(self.artifact, ROOT, TARGET, self.pin, False)
            cold.assert_not_called()
            with self.assertRaisesRegex(ValueError, "authoritative"):
                method(missing, ROOT, TARGET, "", False)
            cold.assert_not_called()


class ProducerContextTests(unittest.TestCase):
    def test_only_exact_upstream_main_may_publish(self):
        producer = runpy.run_path(str(ROOT / "tools/ci_anchor_producer.py"))
        verify = producer["verify_producer_context"]
        sha = "a" * 40
        env = {"GITHUB_ACTIONS": "true", "GITHUB_REPOSITORY_ID": "1500105818",
               "GITHUB_REF": "refs/heads/main", "GITHUB_EVENT_NAME": "push",
               "GITHUB_SHA": sha, "GITHUB_RUN_ID": "10", "GITHUB_RUN_ATTEMPT": "1"}
        verify(env, sha)
        verify({**env, "GITHUB_EVENT_NAME": "workflow_dispatch"}, sha)
        for key, value in (
                ("GITHUB_ACTIONS", "false"), ("GITHUB_REPOSITORY_ID", "2"),
                ("GITHUB_REF", "refs/heads/topic"), ("GITHUB_EVENT_NAME", "pull_request_target"),
                ("GITHUB_SHA", "b" * 40), ("GITHUB_RUN_ID", "0"),
                ("GITHUB_RUN_ATTEMPT", "")):
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "exact upstream main"):
                verify({**env, key: value}, sha)


class WindowsBootstrapRoutingTests(unittest.TestCase):
    # Portable control-flow coverage: stub only host/audit and the native builds.
    # The hosted Windows recovery lane independently runs the real executables.
    def test_public_install_without_artifact_result_publishes_all_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            payload = {"zincar1.exe": b"compiler", "zincar-as.exe": b"assembler",
                       "zincar-jit.exe": b"runner"}

            def staged_build(args, *, cwd, env, check):
                self.assertEqual(args[-2:], ["tools/windows_cold.py", "--staged"])
                self.assertTrue(check)
                (cwd / "bin").mkdir()
                for name in ("zincar1.exe", "zincar-as.exe"):
                    (cwd / "bin" / name).write_bytes(payload[name])

            build_runner = mock.Mock(return_value=payload["zincar-jit.exe"])
            main = BOOTSTRAP["main"]
            with mock.patch.dict(main.__globals__, {
                "ROOT": root, "host_target": lambda: "windows-x86_64",
                "audit_anchors": mock.Mock(), "stage_sources": mock.Mock(),
                "subprocess": mock.Mock(run=mock.Mock(side_effect=staged_build),
                                        CalledProcessError=subprocess.CalledProcessError),
                "build_windows_jit": build_runner,
            }), mock.patch.dict(os.environ, {"SystemRoot": str(root)}):
                self.assertEqual(main(["--install"]), 0)
            build_runner.assert_called_once()
            cache = root / ".build/windows-x86_64"
            release = cache / (cache / "current").read_text().strip()
            self.assertEqual({p.name: p.read_bytes() for p in release.iterdir()}, payload)

    def test_compare_cold_copies_pair_without_installing_jit(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            result = root / "result"
            result.mkdir()

            def staged_build(args, *, cwd, env, check):
                (cwd / "bin").mkdir()
                (cwd / "bin/zincar1.exe").write_bytes(b"compiler")
                (cwd / "bin/zincar-as.exe").write_bytes(b"assembler")

            cold = BOOTSTRAP["windows_bootstrap"]
            with mock.patch.dict(cold.__globals__, {
                "ROOT": root, "stage_sources": mock.Mock(),
                "subprocess": mock.Mock(run=mock.Mock(side_effect=staged_build),
                                        CalledProcessError=subprocess.CalledProcessError),
                "build_windows_jit": mock.Mock(side_effect=AssertionError("cold must not build JIT")),
            }), mock.patch.dict(os.environ, {"SystemRoot": str(root)}):
                self.assertEqual(cold(False, result=result), 0)
            self.assertEqual((result / "compiler").read_bytes(), b"compiler")
            self.assertEqual((result / "assembler").read_bytes(), b"assembler")
            self.assertFalse((root / ".build").exists())


if __name__ == "__main__":
    unittest.main()
