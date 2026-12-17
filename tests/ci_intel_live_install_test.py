"""Contract checks for replacing and comparing the current native tool pair."""
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
LIVE = runpy.run_path(str(ROOT / "tests/ci_intel_live_install.py"))
PREP = LIVE["PREP"]


class LiveReplay(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="intel-live-unit-")
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        out = self.root / ".build/test"
        out.mkdir(parents=True)
        self.raw = {name: name.encode("ascii") + b"\n" for name in PREP["TEST"]}
        self.expected = PREP["file_digests"](self.raw)
        for name, payload in self.raw.items():
            target = self.root / ".build" / name
            target.write_bytes(payload)
            target.chmod(0o700)

    def replay(self, producer):
        root = self.root

        class FakeTools:
            def __init__(self, target, mode):
                assert (target, mode) == ("macos-x86_64", "auto")

            def ensure_anchor(self):
                return "frozen-c", "frozen-as"

            def anchor_label(self):
                return "frozen-label"

            def build_test_tools(self, compiler, assembler, label):
                assert (compiler, assembler, label) == ("frozen-c", "frozen-as", "frozen-label")
                return producer()

        with patch.object(runpy, "run_path", return_value={"Tools": FakeTools}):
            LIVE["rebuild_current"](root, "macos-x86_64", self.expected)

    def replace(self, raw):
        for name, payload in raw.items():
            target = self.root / ".build" / name
            new = target.with_name(target.name + ".new")
            new.write_bytes(payload)
            new.chmod(0o700)
            new.replace(target)
        return 0

    def test_fresh_same_bytes(self):
        self.replay(lambda: self.replace(self.raw))

    def test_same_old_files_without_build_fail(self):
        with self.assertRaisesRegex(ValueError, "fresh live compiled tool differs"):
            self.replay(lambda: 0)

    def test_fresh_different_bytes_fail(self):
        with self.assertRaisesRegex(ValueError, "fresh live compiled tool differs"):
            self.replay(lambda: self.replace({**self.raw, "test/zincar1": b"other"}))

    def test_input_inventory_tracks_live_compiler_and_lib_bytes(self):
        folder = self.root / "compiler"
        folder.mkdir()
        a = folder / "main.zcr"
        a.write_bytes(b"original")
        lib = self.root / "lib"
        lib.mkdir()
        b = lib / "stdio.zcr"
        b.write_bytes(b"lib")
        fn = PREP["source_input_digest"]
        with patch.dict(fn.__globals__, {"BOOT": {"source_inputs": lambda _: [a, b]}}):
            initial = fn(self.root)
            a.write_bytes(b"other")
            self.assertNotEqual(fn(self.root), initial)
            a.write_bytes(b"original")
            b.write_bytes(b"other")
            self.assertNotEqual(fn(self.root), initial)


if __name__ == "__main__":
    unittest.main()
