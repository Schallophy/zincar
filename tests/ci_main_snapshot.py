"""Local current-tool experiment: classify real Git trees and reject wrong snapshot identity."""
import os
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
SNAP = runpy.run_path(str(ROOT / "tools/ci_main_snapshot.py"))
A, B = "a" * 40, "b" * 40
C = "c" * 64


def git(cwd, *args):
    return subprocess.check_output(["git", "-C", str(cwd), *args], stderr=subprocess.DEVNULL).strip().decode()


class SourceRoute(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        git(self.root, "init", "-b", "main")
        git(self.root, "config", "user.name", "Fixture")
        git(self.root, "config", "user.email", "local@example.invalid")
        for name in ("docs/guide.md", "compiler/main.zcr", "rt/current.zcr",
                     "tests/golden/test.sha", "bootstrap/old/PROVENANCE.md", "tests/fixtures/name.zcr"):
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("original")
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "exact base")
        self.base = git(self.root, "rev-parse", "HEAD")
        git(self.root, "switch", "-c", "pr")

    def merge(self, *args, **kwargs):
        git(self.root, "add", ".")
        git(self.root, "commit", "-m", "test change")
        head = git(self.root, "rev-parse", "HEAD")
        git(self.root, "switch", "main")
        git(self.root, "merge", "--no-ff", "pr", "-m", "tested merge")
        merged = git(self.root, "rev-parse", "HEAD")
        return SNAP["decision"](self.root, *args or (self.base, head, merged), **kwargs)

    def test_docs_and_goldens_use_exact_base_direct(self):
        (self.root / "docs/guide.md").write_text("new prose")
        (self.root / "tests/golden/test.sha").write_text("new witness")
        (self.root / "tests/fixtures/name.zcr").write_text("new standalone fixture")
        self.assertEqual(self.merge(), "direct")

    def test_live_compiler_change_rebuilds_current_tools(self):
        (self.root / "compiler/main.zcr").write_text("new compiler")
        self.assertEqual(self.merge(), "rebuild")

    def test_moved_frozen_input_to_docs_stays_full(self):
        git(self.root, "mv", "bootstrap/old/PROVENANCE.md", "docs/historic.md")
        self.assertEqual(self.merge(), "full")

    def test_runtime_and_unknown_require_full(self):
        (self.root / "rt/current.zcr").write_text("new runtime")
        (self.root / "new-configuration").write_text("unknown")
        self.assertEqual(self.merge(), "full")

    def test_even_data_symlink_changes_stay_full(self):
        if os.name == "nt":
            self.skipTest("Windows fixture may lack symbolic link privileges")
        p = self.root / "docs/guide.md"
        p.unlink()
        p.symlink_to("../compiler/main.zcr")
        self.assertEqual(self.merge(), "full")

    def test_supervised_build_rejects_ignored_local_input(self):
        SNAP["ensure_clean"](self.root, self.base)
        (self.root / ".git/info/exclude").write_text("compiler/ignored.zcr\n")
        (self.root / "compiler/ignored.zcr").write_text("not tracked")
        with self.assertRaisesRegex(ValueError, "clean checked-out exact commit"):
            SNAP["ensure_clean"](self.root, self.base)

    def test_forced_diagnostic_and_wrong_exact_head_fail_closed(self):
        (self.root / "docs/guide.md").write_text("new prose")
        self.assertEqual(self.merge(full=True), "full")
        self.assertEqual(SNAP["decision"](self.root, self.base, A,
                         git(self.root, "rev-parse", "HEAD")), "full")


class SnapshotProof(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name) / "artifact"
        self.pair = {"compiler": b"compiler-data", "assembler": b"asm-data"}
        self.pin = SNAP["publish"](self.folder, "macos-aarch64", A, C, self.pair)

    def read(self, target="macos-aarch64", base=A, closure=C, pin=None):
        return SNAP["trusted_bytes"](self.folder, target, base, closure, pin or self.pin)

    def test_verified_disposable_pair(self):
        self.assertEqual(self.read(), self.pair)

    def test_target_commit_closure_and_pin_are_all_required(self):
        for values in ({"target": "linux-x86_64"}, {"base": B}, {"closure": "d" * 64},
                       {"pin": "e" * 64}):
            with self.subTest(values=values), self.assertRaises(ValueError):
                self.read(**values)

    def test_scratch_tools_do_not_overwrite_compiler_source_folder(self):
        work = self.folder.parent / "staged"
        (work / "compiler").mkdir(parents=True)
        source = work / "compiler/main.zcr"
        source.write_text("live compiler source")
        compiler, assembler = SNAP["pair_in"](work, "macos-aarch64", self.pair)
        self.assertEqual(compiler.read_bytes(), self.pair["compiler"])
        self.assertEqual(assembler.read_bytes(), self.pair["assembler"])
        self.assertEqual(source.read_text(), "live compiler source")

    def test_wrong_tool_role_fails_even_when_manifest_is_rehashed(self):
        path = self.folder / "manifest.json"
        raw = path.read_bytes().replace(b"anchored-current-pair", b"optimized-install-tool")
        path.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "tool closure or role"):
            self.read(pin=SNAP["digest"](raw))

    def test_current_receipt_cannot_move_between_merge_or_target(self):
        native = runpy.run_path(str(ROOT / "tests/ci_main_snapshot_native.py"))
        receipt_dir = self.folder.parent / "receipts"
        receipt_dir.mkdir()
        receipt = native["audit_receipt"](receipt_dir, "macos-aarch64", A, self.pair)
        read = native["verified_receipt"]
        self.assertEqual(read(receipt, "macos-aarch64", A), self.pair)
        with self.assertRaisesRegex(ValueError, "wrong source"):
            read(receipt, "macos-aarch64", B)
        with self.assertRaisesRegex(ValueError, "wrong source"):
            read(receipt, "linux-x86_64", A)
        (receipt / "assembler").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "receipt changed"):
            read(receipt, "macos-aarch64", A)

    def test_windows_install_normalizes_source_alias_not_redirected_cache(self):
        if os.name == "nt":
            self.skipTest("portable alias fixture requires ordinary symbolic-link creation")
        native = runpy.run_path(str(ROOT / "tests/ci_main_snapshot_native.py"))
        receipt_dir = self.folder.parent / "win-receipts"
        receipt_dir.mkdir()
        receipt = native["audit_receipt"](receipt_dir, "windows-x86_64", A, self.pair)
        native["BOOT"]["build_windows_jit"] = lambda _: b"stub runner; path fixture only"
        source = self.folder.parent / "exact source root"
        (source / "tools").mkdir(parents=True)
        (source / "tools/jit_windows.c").write_text("native runner fixture input")
        alias = self.folder.parent / "alias to exact root"
        alias.symlink_to(source, target_is_directory=True)
        install = native["install_pair"]
        install(alias, "windows-x86_64", receipt, A)
        cache = source / ".build/windows-x86_64"
        active = cache / (cache / "current").read_text().strip()
        self.assertEqual((active / "zincar1.exe").read_bytes(), self.pair["compiler"])
        self.assertEqual((active / "zincar-as.exe").read_bytes(), self.pair["assembler"])
        blocked = self.folder.parent / "blocked"
        blocked.mkdir()
        (blocked / ".build").symlink_to(source / ".build", target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "start without a cache"):
            install(blocked, "windows-x86_64", receipt, A)
        self.assertEqual((active / "zincar1.exe").read_bytes(), self.pair["compiler"])

    def test_tampered_compiler_fails_before_use(self):
        (self.folder / "compiler").write_bytes(b"not the authorized tool")
        with self.assertRaisesRegex(ValueError, "invalid exact-main compiler"):
            self.read()


if __name__ == "__main__":
    unittest.main()
