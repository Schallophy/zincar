"""Reject altered Actions archives and unexpected entries without execution."""
import hashlib
from pathlib import Path
import runpy
import stat
from tempfile import TemporaryDirectory
import unittest
import warnings
import zipfile

ROOT = Path(__file__).resolve().parents[1]
READ = runpy.run_path(str(ROOT / "tools/ci_anchor_bundle.py"))["read_archive"]


class ArchiveTests(unittest.TestCase):
    def setUp(self):
        root = TemporaryDirectory()
        self.addCleanup(root.cleanup)
        self.path = Path(root.name) / "anchor.zip"

    def make(self, entries):
        with zipfile.ZipFile(self.path, "w", compression=zipfile.ZIP_DEFLATED) as f:
            with warnings.catch_warnings():
                warnings.simplefilter("ignore", UserWarning)
                for name, payload in entries:
                    f.writestr(name, payload)
        return hashlib.sha256(self.path.read_bytes()).hexdigest()

    def test_exact_inventory(self):
        pin = self.make([("manifest.json", b"manifest"), ("compiler", b"tool")])
        self.assertEqual(READ(self.path, pin, ["compiler"]),
                         {"manifest.json": b"manifest", "compiler": b"tool"})
        with self.assertRaisesRegex(ValueError, "digest mismatch"):
            READ(self.path, "0" * 64, ["compiler"])
        with self.assertRaisesRegex(ValueError, "missing authoritative"):
            READ(self.path, "", ["compiler"])

    def test_entries_may_not_duplicate_escape_or_link(self):
        symlink = zipfile.ZipInfo("compiler")
        symlink.create_system = 3
        symlink.external_attr = (stat.S_IFLNK | 0o777) << 16
        for entries in [
                [("../compiler", b"escape")],
                [("compiler", b"first"), ("compiler", b"second")],
                [(symlink, b"outside")],
                [("compiler", b"")],
                [("compiler", b"x" * (16 * 1024 * 1024 + 1))]]:
            pin = self.make([("manifest.json", b"manifest"), *entries])
            with self.subTest(names=[str(e[0]) for e in entries]), self.assertRaises(ValueError):
                READ(self.path, pin, ["compiler"])


if __name__ == "__main__":
    unittest.main()
