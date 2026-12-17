"""Check that the private receipt cannot silently substitute a different identity."""
import os
from pathlib import Path
import runpy
import tempfile
import unittest
from unittest.mock import patch

TRIAL = runpy.run_path(str(Path(__file__).with_name("ci_intel_install.py")))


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
                         "tree": "2" * 40, "format": "intel-exact-run-install-v1",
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
        source = (alias.resolve(strict=True) / ".build")
        self.assertEqual(source, self.root / ".build")
        TRIAL["publish"](source, self.receipt, self.identity)
        receipt_link = self.root / "receipt-link"
        receipt_link.symlink_to(self.receipt, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "non-regular.*directory"):
            TRIAL["receive"](receipt_link, self.strict, self.identity)
        self.no_install()
        source.rename(self.cold)
        source.symlink_to(self.cold, target_is_directory=True)
        self.assertEqual((alias.resolve(strict=True) / ".build"), source)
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


    def test_publication_uses_verified_pair_and_rejects_substitution(self):
        self.publish()
        staged = []

        class Ready:
            def __init__(self, *_):
                pass

            seed_stale = c1_stale = asm_stale = base_stale = lambda self: False

        def publication(root, target, compiler, assembler):
            self.assertEqual(target, "macos-x86_64")
            self.assertEqual(compiler.read_bytes(), self.raw["test/zincar1"])
            self.assertEqual(assembler.read_bytes(), self.raw["test/zincar-as"])
            staged.append(True)

        fn = TRIAL["publish_verified"]
        pair = {"compiler": TRIAL["digest"](self.raw["test/zincar1"]),
                "assembler": TRIAL["digest"](self.raw["test/zincar-as"])}
        with patch.object(runpy, "run_path", return_value={"Tools": Ready}), patch.dict(
                fn.__globals__, {"BOOT": {"publish_posix_install": publication},
                                 "installed_pin": lambda root: pair}):
            self.assertEqual(fn(self.strict, self.receipt, self.identity), pair)
        self.assertFalse((self.strict / ".build/test").exists())
        another = self.root / "strict-bad"
        another.mkdir()
        with patch.object(runpy, "run_path", return_value={"Tools": Ready}), patch.dict(
                fn.__globals__, {"BOOT": {"publish_posix_install": publication},
                                 "installed_pin": lambda root: {**pair, "compiler": "0" * 64}}):
            with self.assertRaisesRegex(ValueError, "differs from"):
                fn(another, self.receipt, self.identity)
        self.assertEqual(staged, [True, True])


class TestPolicy(unittest.TestCase):
    def test_advisory_is_fail_closed(self):
        policy = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                                    "tools/ci_intel_install_policy.py"))
        route = policy["candidate_route"]
        allowed = b"tests/fixtures/line-reader.zcr"
        for event in ("push", "workflow_dispatch", "pull_request_target"):
            self.assertEqual(route(event, reference_python=True, path_reader=lambda *a: [allowed]),
                             "full")
        self.assertEqual(route("pull_request", path_reader=lambda *a: [allowed]), "full")
        for denied in (b"tools/bootstrap.py", b"tools/jit_tools.py", b"cc/codegen.py",
                       b"asm0/zincaras.py", b"bootstrap.lock", b"lib/file.zcr",
                       b".github/workflows/ci.yml", b"tests/new-fixture.zcr"):
            self.assertEqual(route("pull_request", reference_python=True,
                                   path_reader=lambda *a: [allowed, denied]), "full")
        self.assertEqual(route("pull_request", reference_python=True,
                               path_reader=lambda *a: []), "full")
        def bad(*args):
            raise ValueError("merge parents not exact")
        self.assertEqual(route("pull_request", reference_python=True, path_reader=bad), "full")
        self.assertEqual(route("pull_request", reference_python=True,
                               path_reader=lambda *a: [allowed]), "review-eligible")


if __name__ == "__main__":
    unittest.main(verbosity=2)
