"""Check that the private receipt cannot silently substitute a different identity."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import runpy
import subprocess
import tempfile
import unittest
from unittest.mock import patch

TRIAL = runpy.run_path(str(Path(__file__).with_name("ci_intel_reuse.py")))


class TestReceipt(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="intel-receipt-")
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        self.cold = self.root / "staged-cache"
        self.strict = self.root / "strict"
        self.receipt = self.root / "prepared"
        for path in (self.cold, self.strict):
            path.mkdir()
        self.identity = {"host": "macos-x86_64", "revision": "1" * 40,
                         "tree": "2" * 40, "format": "intel-exact-run-prep-v1",
                         "chain": [{"name": "2026.12.17-123abcd"}]}
        tools, origins = TRIAL["entries"](self.identity["chain"])
        header = bytes.fromhex("cffaedfe070000010000000002000000")
        self.raw = {name: header + bytes(16) + name.encode("ascii") for name in tools}
        self.raw.update({name: b"same-revision\n" for name in origins})
        TRIAL["materialize"](self.cold, self.raw, self.identity)

    def publish(self):
        TRIAL["publish"](self.cold, self.receipt, self.identity)

    def receive(self, **kw):
        return TRIAL["receive"](self.receipt, self.strict, {**self.identity, **kw})

    def no_install(self):
        self.assertFalse(os.path.lexists(self.strict / ".build"))

    def test_exact_bytes_and_no_test_results_transplanted(self):
        # An actual cold .build tree also has runner-local extras; the fixed
        # allowlist deliberately does not capture test success or run cache.
        (self.cold / "runner").write_bytes(b"do not carry")
        self.publish()
        self.assertEqual(self.receive(), TRIAL["file_digests"](self.raw))
        dest = self.strict / ".build"
        self.assertEqual(TRIAL["contents"](dest, self.identity), self.raw)
        self.assertFalse((dest / "runner").exists())
        self.assertFalse((dest / "manifest.json").exists())
        self.assertFalse((self.strict / ".cache").exists())

    def test_trusted_stage_alias_canonicalizes_only_own_parent(self):
        self.cold.rename(self.root / ".build")
        alias = self.root / "tmp-alias"
        alias.symlink_to(self.root, target_is_directory=True)
        source = TRIAL["BOOT"]["staged_prepare_path"](alias)
        self.assertEqual(source, self.root / ".build")
        TRIAL["publish"](source, self.receipt, self.identity)
        receipt_link = self.root / "receipt-link"
        receipt_link.symlink_to(self.receipt, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "non-regular.*directory"):
            TRIAL["receive"](receipt_link, self.strict, self.identity)
        self.no_install()
        source.rename(self.cold)
        source.symlink_to(self.cold, target_is_directory=True)
        self.assertEqual(TRIAL["BOOT"]["staged_prepare_path"](alias), source)
        with self.assertRaisesRegex(ValueError, "non-regular.*directory"):
            TRIAL["publish"](source, self.root / "other", self.identity)
        self.assertFalse((self.root / "other").exists())

    def test_different_revision_or_tree_rejected(self):
        self.publish()
        for kw in ({"revision": "3" * 40}, {"tree": "3" * 40}, {"chain": []}):
            with self.assertRaisesRegex(ValueError, "identity"):
                self.receive(**kw)
            self.no_install()

    def test_wrong_host_or_binary_artifact_rejected(self):
        self.publish()
        with self.assertRaisesRegex(ValueError, "identity"):
            self.receive(host="macos-aarch64")
        leaf = self.receipt / "zincar1.macos"
        leaf.write_bytes(leaf.read_bytes() + b"corrupt by one suffix")
        with self.assertRaisesRegex(ValueError, "digest"):
            self.receive()
        self.no_install()

    def test_symlink_or_unlisted_file_rejected(self):
        self.publish()
        leaf = self.receipt / "zincar1.macos"
        leaf.unlink()
        leaf.symlink_to(self.cold / leaf.name)
        with self.assertRaisesRegex(ValueError, "linked"):
            self.receive()
        leaf.unlink()
        leaf.write_bytes(self.raw[leaf.name])
        (self.receipt / "runner").write_bytes(b"unexpected file")
        with self.assertRaisesRegex(ValueError, "inventory"):
            self.receive()
        self.no_install()

    def test_warm_and_wrong_architecture_rejected(self):
        self.publish()
        (self.strict / ".build").mkdir()
        with self.assertRaisesRegex(ValueError, "must be cold"):
            self.receive()
        leaf = self.cold / "zincar1.macos"
        leaf.write_bytes(bytes(32))
        with self.assertRaisesRegex(ValueError, "architecture"):
            TRIAL["publish"](self.cold, self.root / "other", self.identity)

    def test_missing_or_invalid_origin_does_not_publish(self):
        (self.cold / "test/zincar-as.origin").unlink()
        with self.assertRaises(FileNotFoundError):
            self.publish()
        self.assertFalse(self.receipt.exists())
        self.no_install()


class TestPairs(unittest.TestCase):
    def run_trial(self, corrupt=False):
        with tempfile.TemporaryDirectory(prefix="intel-pairs-") as temp:
            root = Path(temp).resolve() / "tracked"
            folder = root / "tests"
            folder.mkdir(parents=True)
            script = folder / "ci_intel_reuse.py"
            script.write_text("""import json, pathlib, sys
assert pathlib.Path.cwd().name == sys.argv[2]
assert not pathlib.Path(".build").exists()
pathlib.Path(".build").mkdir()
pin = 'b' * 64 if __CORRUPT__ and sys.argv[2] == "reuse" else 'a' * 64
data = {"digest": pin, "mode": sys.argv[2], "receipt_seconds": 0.1, "tool_seconds": 0.2}
print("INTEL CI prepared-record " + json.dumps(data))
""".replace("__CORRUPT__", repr(corrupt)), encoding="utf-8")

            def git(*args):
                return subprocess.check_output(["git", *args], cwd=root).strip().decode("ascii")

            git("init", "-q")
            git("add", "--", "tests/ci_intel_reuse.py")
            git("-c", "user.name=Test", "-c", "user.email=t@example.test",
                "-c", "commit.gpgsign=false", "commit", "-qm", "test")
            identity = {"revision": git("rev-parse", "HEAD")}

            def simulated_metadata(checkout):
                return {"revision": subprocess.check_output(
                    ["git", "rev-parse", "HEAD"], cwd=checkout).strip().decode("ascii")}

            captured = StringIO()
            trial = TRIAL["paired_preparation"]
            with redirect_stdout(captured), patch.dict(trial.__globals__, {
                "ROOT": root, "__file__": str(script), "metadata": simulated_metadata,
            }):
                trial(root, root.parent / "receipt", identity, pairs=2)
            self.assertFalse((root / ".build").exists())
            report = captured.getvalue()
            self.assertIn("sample=1 order=fresh,reuse", report)
            self.assertIn("sample=2 order=reuse,fresh", report)
            self.assertIn("INTEL CI PAIR PASS pairs=2", report)

    def test_real_clones_and_alternating_order(self):
        self.run_trial()

    def test_different_digest_not_green(self):
        with self.assertRaisesRegex(ValueError, "tool bytes differ"):
            self.run_trial(corrupt=True)


if __name__ == "__main__":
    unittest.main(verbosity=2)
