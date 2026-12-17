"""Check that the private receipt cannot silently substitute a different identity."""
import os
import json
from pathlib import Path
import runpy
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
                         "tree": "2" * 40, "format": "intel-strict-same-job-prep-v1",
                         "chain": [{"name": "2026.12.17-123abcd"}]}
        tools, origins = TRIAL["entries"](self.identity["chain"])
        header = bytes.fromhex("cffaedfe070000010000000002000000")
        self.raw = {name: header + bytes(16) + name.encode("ascii") for name in tools}
        self.raw.update({name: b"same-revision\n" for name in origins})
        TRIAL["materialize"](self.cold, self.raw, self.identity)

    def publish(self):
        self.pin = TRIAL["publish"](self.cold, self.receipt, self.identity)

    def receive(self, **kw):
        return TRIAL["receive"](self.receipt, self.strict, {**self.identity, **kw}, self.pin)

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
        self.pin = TRIAL["publish"](source, self.receipt, self.identity)
        receipt_link = self.root / "receipt-link"
        receipt_link.symlink_to(self.receipt, target_is_directory=True)
        with self.assertRaisesRegex(ValueError, "non-regular.*directory"):
            TRIAL["receive"](receipt_link, self.strict, self.identity, self.pin)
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
        (self.receipt / "runner").unlink()
        (self.receipt / "extra-empty").mkdir()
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


    def test_job_and_python_identity_cannot_be_reused(self):
        self.identity.update(job={"GITHUB_RUN_ID": "10"}, python={"executable": "trusted-ref"})
        self.publish()
        for change in ({"job": {"GITHUB_RUN_ID": "11"}},
                       {"job": {"GITHUB_RUN_ID": "10", "GITHUB_RUN_ATTEMPT": "2"}},
                       {"python": {"executable": "other-ref"}}):
            with self.assertRaisesRegex(ValueError, "identity"):
                self.receive(**change)
            self.no_install()

    def test_missing_receipt_still_executes_real_trust_path(self):
        calls = []

        def record(argv, *, cwd, check):
            self.assertEqual(cwd, self.strict)
            self.assertIs(check, True)
            calls.append(argv)

        with patch("subprocess.run", side_effect=record):
            TRIAL["strict"](self.strict, self.receipt)
        self.assertEqual(calls[0][-3:], ["tests/ci_source_install.py", "verify", "macos-x86_64"])
        self.assertEqual(calls[1][-5:], ["test", "-j", "4", "--trust", "--strict"])

    def test_invalid_receipt_does_not_run_cached_or_fallback_test(self):
        self.publish()
        unknown = self.receipt / "extra"
        unknown.write_bytes(b"do not ignore")
        with patch.dict(TRIAL["strict"].__globals__, {"metadata": lambda _: self.identity}), patch(
                "subprocess.run") as child, patch.dict(os.environ, {
                    "ZINCAR_INTEL_COLD_MANIFEST": self.pin,
                }):
            with self.assertRaisesRegex(ValueError, "inventory"):
                TRIAL["strict"](self.strict, self.receipt)
            child.assert_not_called()
        self.no_install()

    def test_rewritten_manifest_cannot_approve_rewritten_tool(self):
        self.publish()
        leaf = self.receipt / "zincar1.macos"
        altered = leaf.read_bytes() + b"suffix"
        leaf.write_bytes(altered)
        manifest = self.receipt / "manifest.json"
        forged = json.loads(manifest.read_bytes())
        forged["files"]["zincar1.macos"] = TRIAL["digest"](altered)
        manifest.write_bytes(TRIAL["canonical"](forged))
        with self.assertRaisesRegex(ValueError, "does not match the completed cold step"):
            self.receive()
        self.no_install()

    def test_job_scope_pins_run_attempt_and_checkout(self):
        env = {"GITHUB_ACTIONS": "true", "GITHUB_JOB": "macos_x64",
               "GITHUB_SHA": "1" * 40, "GITHUB_REPOSITORY_ID": "123",
               "GITHUB_RUN_ID": "456", "GITHUB_RUN_ATTEMPT": "1",
               "RUNNER_TEMP": str(self.root)}
        self.assertEqual(TRIAL["job_identity"](env)["GITHUB_RUN_ID"], "456")
        for patch_env in ({"GITHUB_JOB": "windows"}, {"GITHUB_SHA": "bad"},
                          {"GITHUB_RUN_ID": "../x"}, {"GITHUB_RUN_ATTEMPT": "0"}):
            with self.assertRaisesRegex(ValueError, "exact Actions job"):
                TRIAL["job_identity"]({**env, **patch_env})


    def test_install_fallback_runs_actual_from_empty_entrypoint(self):
        env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "main",
               "ZINCAR_INTEL_INSTALL_ROUTE": "receipt"}
        checks = (env, {**env, "GITHUB_EVENT_NAME": "push"},
                  {**env, "GITHUB_BASE_REF": "dev"}, {**env, "ZINCAR_INTEL_INSTALL_ROUTE": "unknown"})
        for conditions in checks:
            with self.subTest(conditions=conditions), patch.dict(os.environ, conditions), patch(
                    "subprocess.run") as child:
                TRIAL["installed"](self.strict, self.receipt)
                self.assertEqual(child.call_args.args[0][-3:],
                                 ["tests/ci_source_install.py", "installed", "macos-x86_64"])
                self.no_install()

    def test_admitted_install_runs_verified_live_rebuild_and_full_native_checks(self):
        self.publish()
        actions = []
        env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "main",
               "ZINCAR_INTEL_INSTALL_ROUTE": "receipt", "ZINCAR_INTEL_COLD_MANIFEST": self.pin}
        pair = {"jitc": "accepted-current-c", "assembler": "accepted-current-as"}

        def publish_live(root, receipt, pin):
            self.assertEqual((root, receipt, pin), (self.strict, self.receipt, self.pin))
            self.receive()
            actions.append("verified-live-rebuild+publisher")
            return pair

        def native(host):
            self.assertEqual(host, "macos-x86_64")
            actions.append("full-native-checks")

        def script(path):
            if Path(path).name == "ci_intel_live_install.py":
                return {"publish_live": publish_live, "actual_fingerprint": lambda _: pair}
            self.assertEqual(Path(path).name, "ci_source_install.py")
            return {"posix_installed": native}

        with patch.dict(os.environ, env), patch.object(runpy, "run_path", side_effect=script):
            TRIAL["installed"](self.strict, self.receipt)
        self.assertEqual(actions, ["verified-live-rebuild+publisher", "full-native-checks"])
        self.assertTrue(self.receipt.is_dir())  # still available for independent strict

    def test_admitted_install_bad_pin_prevents_publishing(self):
        self.publish()
        env = {"GITHUB_EVENT_NAME": "pull_request", "GITHUB_BASE_REF": "main",
               "ZINCAR_INTEL_INSTALL_ROUTE": "receipt", "ZINCAR_INTEL_COLD_MANIFEST": "0" * 64}

        def try_receive(root, receipt, pin):
            TRIAL["receive"](receipt, root, self.identity, pin)
            self.fail("verification must deny the publication")

        with patch.dict(os.environ, env), patch.object(
                runpy, "run_path", return_value={"publish_live": try_receive}), patch(
                "subprocess.run") as child:
            with self.assertRaisesRegex(ValueError, "completed cold step"):
                TRIAL["installed"](self.strict, self.receipt)
            child.assert_not_called()
        self.no_install()


if __name__ == "__main__":
    unittest.main(verbosity=2)
