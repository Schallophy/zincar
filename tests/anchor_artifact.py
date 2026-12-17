"""Test authorization and fail-closed behavior without running artifact bytes."""
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
MODE = runpy.run_path(str(ROOT / "tools/anchor_artifact.py"))
TARGET = "linux-x86_64"
SOURCE = {"format": "zincar-frozen-anchor-v1", "target": TARGET,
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
        for change in ({"recipe": {"input": "changed"}},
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


if __name__ == "__main__":
    unittest.main()
