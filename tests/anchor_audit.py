"""Tests for the source-only anchor inventory: python3 -I -B tests/anchor_audit.py."""

from pathlib import Path
import runpy
import shutil
import subprocess
import tempfile
import unittest


REPO = Path(__file__).resolve().parents[1]
AUDIT = runpy.run_path(str(REPO / "tools/anchor_audit.py"))
BOOT = runpy.run_path(str(REPO / "tools/bootstrap.py"))


@unittest.skipUnless((REPO / "bootstrap.lock").is_file(), "historical inventory retired")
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

    def latest_manifest(self):
        name = self.original[-1]["name"]
        manifests = sorted((self.root / "bootstrap" / name / "src" / "compiler").glob("*.modules"))
        self.assertTrue(manifests)
        return name, manifests[0]

    def test_manifests_are_allowed_digested_and_keep_old_prefix(self):
        before_pins = self.pins.read_text(encoding="utf-8")
        name, manifest = self.latest_manifest()
        pin = self.original[-1]
        self.assertEqual(pin["module_files"],
                         len(list(manifest.parent.glob("*.modules"))))
        original = manifest.read_bytes()
        self.assertNotIn(b"compiler/limits.zcr\n", original)
        manifest.write_bytes(original + b"compiler/limits.zcr\n")
        with self.assertRaisesRegex(ValueError, "anchor pin mismatch"):
            AUDIT["verify"](self.root)
        changed = AUDIT["describe_anchor"](self.root, name)
        self.assertNotEqual(changed["sha256"], pin["sha256"])
        self.assertNotEqual(changed["source_bytes"], pin["source_bytes"])
        self.assertEqual(changed["module_files"], pin["module_files"])
        manifest.write_bytes(original)
        self.assertEqual(AUDIT["verify"](self.root), self.original)
        self.assertEqual(self.pins.read_text(encoding="utf-8"), before_pins)

    def test_snapshot_module_policy_keeps_old_anchors_flag_free(self):
        policy = runpy.run_path(str(self.root / "tools/tool_policy.py"))
        old_name = next(pin["name"] for pin in self.original if "module_files" not in pin)
        old = self.root / "bootstrap" / old_name / "src"
        self.assertEqual(policy["snapshot_module_args"](old, "as"), [])
        self.assertEqual(policy["snapshot_module_args"](old, "main"), [])
        name, manifest = self.latest_manifest()
        latest = self.root / "bootstrap" / name / "src"
        main_manifest = manifest.parent / "main.modules"
        expected = ["--module-source=" + line for line in
                    main_manifest.read_text(encoding="ascii").splitlines()]
        self.assertEqual(policy["snapshot_module_args"](latest, "main"), expected)

    def test_invalid_manifest_content_or_location_is_rejected(self):
        name, manifest = self.latest_manifest()
        original = manifest.read_bytes()
        for payload in (b"../escape.zcr\n", b"compiler/missing.zcr\n",
                        b"compiler/main.zcr", b"compiler/main.zcr\ncompiler/main.zcr\n",
                        b"\xff\n"):
            with self.subTest(payload=payload):
                manifest.write_bytes(payload)
                with self.assertRaisesRegex(ValueError, "invalid bootstrap module manifest"):
                    AUDIT["describe_anchor"](self.root, name)
        manifest.write_bytes(original)
        nested = manifest.parent / "nested"
        nested.mkdir()
        other = nested / manifest.name
        manifest.rename(other)
        try:
            with self.assertRaisesRegex(ValueError, "unexpected bootstrap module manifest"):
                AUDIT["describe_anchor"](self.root, name)
        finally:
            other.rename(manifest)
            nested.rmdir()

    def test_append_uses_exact_prefix_and_detects_unlisted_dir(self):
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


class NativeSourceInventory(unittest.TestCase):
    def setUp(self):
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.root = Path(scratch.name).resolve() / "source"
        self.root.mkdir()
        for name in ("compiler", "lib", "rt", "examples", "bootstrap/native"):
            shutil.copytree(REPO / name, self.root / name)
        (self.root / "tools").mkdir()
        for name in ("bootstrap.sh", "bootstrap.ps1"):
            shutil.copy2(REPO / "tools" / name, self.root / "tools" / name)
        self.manifest = self.root.parent / "sources"
        self.manifest.write_bytes(self.command("--manifest-only").stdout)
        self.assertTrue(self.verify())
        self.assertFalse((self.root / ".build").exists())

    def command(self, *args):
        return subprocess.run(["sh", "tools/bootstrap.sh", *args], cwd=self.root,
                              capture_output=True)

    def verify(self):
        return self.command("--verify-sources", str(self.manifest)).returncode == 0

    def test_native_inventory_is_exact_and_deterministic(self):
        self.assertEqual(self.command("--manifest-only").stdout, self.manifest.read_bytes())
        names = self.manifest.read_text().splitlines()
        self.assertTrue(any("bootstrap/native/" in row for row in names))
        self.assertTrue(any("compiler/main.zcr" in row for row in names))
        self.assertFalse(any("bootstrap.lock" in row or "bootstrap/20" in row for row in names))
        original = self.manifest.read_bytes()
        self.manifest.write_bytes(original + original.splitlines(keepends=True)[0])
        self.assertFalse(self.verify())

    def test_changed_added_and_removed_sources_are_rejected(self):
        source = self.root / "compiler/main.zcr"
        original = source.read_bytes()
        source.write_bytes(original + b"\n")
        self.assertFalse(self.verify())
        source.write_bytes(original)
        extra = self.root / "compiler/native-inventory-extra.zcr"
        extra.write_bytes(b"// additional source\n")
        self.assertFalse(self.verify())
        extra.unlink()
        self.assertTrue(self.verify())
        source.unlink()
        self.assertFalse(self.verify())

    def test_redirected_source_is_rejected(self):
        source = self.root / "compiler/main.zcr"
        outside = self.root.parent / "source.zcr"
        outside.write_bytes(source.read_bytes())
        source.unlink()
        source.symlink_to(outside)
        self.assertFalse(self.verify())
        self.assertNotEqual(self.command("--manifest-only").returncode, 0)


if __name__ == "__main__":
    unittest.main()
