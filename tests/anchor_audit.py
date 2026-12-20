"""Tests for the source-only anchor inventory: python3 -I -B tests/anchor_audit.py."""

from pathlib import Path
import runpy
import shutil
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
AUDIT = runpy.run_path(str(REPO / "tools/anchor_audit.py"))
BOOT = runpy.run_path(str(REPO / "tools/bootstrap.py"))


class AnchorInventory(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve()
        BOOT["stage_sources"](self.root, windows=True)
        self.lock = self.root / "bootstrap.lock"
        self.pins = self.root / AUDIT["PINS"]
        self.original = AUDIT["verify"](self.root)

    def test_frozen_seed_has_exact_source_names_and_bytes(self):
        source = self.root / "seed/main.zcr"
        original = source.read_bytes()
        source.write_bytes(original + b"\n")
        with self.assertRaisesRegex(ValueError, "bootstrap seed pin mismatch: seed/main.zcr"):
            AUDIT["verify"](self.root)
        source.unlink()
        with self.assertRaisesRegex(ValueError, "missing seed/main.zcr"):
            AUDIT["verify"](self.root)
        source.write_bytes(original)

        extra = self.root / "seed/unlisted.zcr"
        extra.write_bytes(b"// unlisted source\n")
        with self.assertRaisesRegex(ValueError, "extra seed/unlisted.zcr"):
            AUDIT["verify"](self.root)
        extra.unlink()
        self.assertEqual(AUDIT["verify"](self.root), self.original)

    def test_modified_source_and_reordered_lock(self):
        frozen = sorted((self.root / "bootstrap").glob("*/src/rt/*.zcr"))[0]
        original = frozen.read_bytes()
        frozen.write_bytes(original + b"\n")
        with self.assertRaisesRegex(ValueError, "anchor pin mismatch"):
            AUDIT["verify"](self.root)
        frozen.write_bytes(original)

        rows = self.lock.read_text(encoding="utf-8").splitlines()
        rows[0] = "chain = " + " ".join(reversed(rows[0].split()[2:]))
        self.lock.write_text("\n".join(rows) + "\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "order mismatch"):
            AUDIT["verify"](self.root)
        with self.assertRaisesRegex(ValueError, "remain the prefix"):
            AUDIT["append_new"](self.root)

    def test_append_uses_exact_prefix_and_detects_unlisted_dir(self):
        for reserved in ("root", "stages", "anchors", "legacy"):
            (self.root / "bootstrap" / reserved).mkdir()
        self.assertEqual(AUDIT["verify"](self.root), self.original)
        for reserved in ("root", "stages", "anchors", "legacy"):
            (self.root / "bootstrap" / reserved).rmdir()
        new = "2099.12.31-deadbee"
        dest = self.root / "bootstrap" / new
        prev = self.root / "bootstrap" / self.original[-1]["name"] / "src"
        shutil.copytree(prev, dest / "src")
        (dest / "PROVENANCE.md").write_text(
            f"# Bootstrap anchor {new}\n\n- Source commit: deadbee{'0' * 33}\n",
            encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "exactly match"):
            AUDIT["verify"](self.root)

        rows = self.lock.read_text(encoding="utf-8").splitlines()
        rows[0] += " " + new
        self.lock.write_text("\n".join(rows) + "\n", encoding="utf-8")
        self.assertEqual(AUDIT["append_new"](self.root), 1)
        verified = AUDIT["verify"](self.root)
        self.assertEqual(verified[:-1], self.original)
        self.assertEqual(verified[-1]["name"], new)
        snapshot = self.pins.read_bytes()
        self.assertEqual(AUDIT["append_new"](self.root), 0)
        self.assertEqual(snapshot, self.pins.read_bytes())


if __name__ == "__main__":
    unittest.main()
