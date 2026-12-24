"""Test authorization and fail-closed behavior without running artifact bytes."""
import os
import sys
import zipfile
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

    def test_native_receipt_has_exact_pair_and_verified_source_manifest(self):
        for name in NAMES:
            (self.artifact / name).unlink()
        names = MODE["native_names"](TARGET)
        source = b"source inventory fixture\n"
        payload = {names[0]: b"current cc", names[1]: b"current as",
                   "source.manifest": source}
        identity = {"format": MODE["NATIVE_ARTIFACT_FORMAT"], "target": TARGET,
                    "revision": "a" * 40, "source_manifest_sha256": MODE["sha"](source)}
        for name, value in payload.items():
            (self.artifact / name).write_bytes(value)
        def write_manifest(content):
            raw = MODE["json_bytes"]({**identity, "tools":
                                      {key: MODE["sha"](value) for key, value in content.items()}})
            self.manifest.write_bytes(raw)
            return MODE["sha"](raw)
        pin = write_manifest(payload)
        self.assertEqual(MODE["metadata"](self.artifact, TARGET, identity, pin), payload)
        with self.assertRaisesRegex(ValueError, "source recipe"):
            MODE["metadata"](self.artifact, TARGET, {**identity, "revision": "b" * 40}, pin)
        # Even a self-consistent tool-digest list cannot replace the separately
        # verified source-manifest identity.
        changed = {**payload, "source.manifest": b"changed source inventory"}
        (self.artifact / "source.manifest").write_bytes(changed["source.manifest"])
        altered_pin = write_manifest(changed)
        with self.assertRaisesRegex(ValueError, "source manifest digest"):
            MODE["metadata"](self.artifact, TARGET, identity, altered_pin)
        (self.artifact / "token_predecessor").write_bytes(b"unrelated historical tool")
        with self.assertRaisesRegex(ValueError, "file inventory"):
            MODE["metadata"](self.artifact, TARGET, identity, altered_pin)

    def test_native_identity_calls_only_the_trusted_source_verifier(self):
        root = self.root
        identity = MODE["native_identity"]
        with mock.patch.object(subprocess, "run") as run:
            result = identity(root, TARGET, "1" * 40, b"source manifest")
            args = run.call_args.args[0]
            self.assertEqual(args[:3], ["sh", str(root / "tools/bootstrap.sh"), "--verify-sources"])
            self.assertEqual(run.call_args.kwargs, {"cwd": root, "check": True})
            self.assertEqual(result["source_manifest_sha256"], MODE["sha"](b"source manifest"))
            self.assertEqual(result["revision"], "1" * 40)
        (root / "bootstrap.lock").write_bytes(b"")
        with self.assertRaisesRegex(ValueError, "native source-root"):
            identity(root, TARGET, "1" * 40, b"source manifest")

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

    def test_old_artifact_cannot_supply_separate_historical_pair(self):
        obsolete = {**SOURCE, "format": "zincar-frozen-anchor-v2"}
        tools = {name: MODE["sha"](self.payload[name]) for name in NAMES[:-2]}
        for name in NAMES[-2:]:
            (self.artifact / name).unlink()
        raw = MODE["json_bytes"]({**obsolete, "tools": tools})
        self.manifest.write_bytes(raw)
        with self.assertRaisesRegex(ValueError, "trusted pin"):
            self.accept()
        with self.assertRaisesRegex(ValueError, "separate pinned function pair"):
            self.accept(pin=MODE["sha"](raw))

    def test_historical_transition_pins_remain_adjacent_and_unique(self):
        pins = [MODE[name] for name in ("OLD", "DYNAMIC", "FUNCTION_DYNAMIC")]
        validate = MODE["require_transitions"]
        for names in (["earlier", *pins], ["earlier", *pins, "newer", "latest"]):
            validate([{"name": name} for name in names])
        for names in (pins[:-1], list(reversed(pins)), [*pins[:2], "extra", pins[-1]],
                      [*pins, pins[-1]]):
            with self.subTest(names=names), self.assertRaisesRegex(ValueError, "pinned"):
                validate([{"name": name} for name in names])

    def test_verifier_routes_historical_and_latest_pairs_separately(self):
        historical = self.root / "stages"
        work = self.root / "zincar-cold-test"
        work.mkdir()
        latest = (historical / "latest/cc", historical / "latest/as")
        latest_dir = latest[0].parent
        latest_dir.mkdir(parents=True)
        for path in latest:
            path.write_bytes(path.name.encode())
        stages = work / ".build/anchor"
        for label in (MODE["OLD"], MODE["DYNAMIC"], MODE["FUNCTION_DYNAMIC"]):
            target = stages / label
            target.mkdir(parents=True)
            for name in ("zincar1", "zincar-as"):
                (target / name).write_bytes((label + name).encode())
        build = mock.Mock()
        build.ensure_anchor.return_value = latest
        verify = mock.Mock(return_value=latest)
        copy = mock.Mock()
        worker = MODE["worker"]
        with mock.patch.dict(worker.__globals__, {
            "runpy": mock.Mock(run_path=mock.Mock(return_value={"Tools": lambda *_: build})),
            "verify_posix": verify, "BOOT": {"copy_current": copy},
        }):
            worker(work, "build-frozen", TARGET)
            worker(work, "verify-current", TARGET)
        path = work / "frozen-tools"
        verify.assert_called_once_with(work, TARGET, build,
                                       (path / NAMES[0], path / NAMES[1]), path / NAMES[2],
                                       (path / NAMES[3], path / NAMES[4]),
                                       (path / NAMES[5], path / NAMES[6]))
        self.assertEqual((path / NAMES[0]).read_bytes(), b"cc")
        self.assertEqual((path / NAMES[5]).read_bytes(), (MODE["FUNCTION_DYNAMIC"] + "zincar1").encode())
        self.assertEqual((path / NAMES[6]).read_bytes(), (MODE["FUNCTION_DYNAMIC"] + "zincar-as").encode())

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
    @unittest.skipUnless((ROOT / "bootstrap.lock").exists(), "historical snapshot stage is not a native input")
    def test_windows_artifact_stage_passes_validated_live_module_registry(self):
        with tempfile.TemporaryDirectory(prefix="zincar-cold-") as tmp:
            work = Path(tmp).resolve()
            MODE["stage"](work, "windows-x86_64", ROOT)
            manifest = Path("compiler/main.modules")
            self.assertEqual((work / manifest).read_bytes(), (ROOT / manifest).read_bytes())
            as_manifest = Path("compiler/as.modules")
            self.assertEqual((work / as_manifest).read_bytes(), (ROOT / as_manifest).read_bytes())
            snapshot_manifests = sorted((ROOT / "bootstrap").glob("*/src/compiler/*.modules"))
            self.assertTrue(snapshot_manifests)
            for source in snapshot_manifests:
                relative = source.relative_to(ROOT)
                self.assertEqual((work / relative).read_bytes(), source.read_bytes())
            worker = runpy.run_path(str(work / "tools/windows_cold.py"))
            route = worker["run_native_suite"]
            mods = worker["TOOL_POLICY"]["live_main_module_args"]()
            names = (work / manifest).read_text(encoding="ascii").splitlines()
            as_mods = worker["TOOL_POLICY"]["live_as_module_args"]()
            as_names = (work / as_manifest).read_text(encoding="ascii").splitlines()
            self.assertEqual(mods, ["--module-source=" + name for name in names])
            self.assertEqual(as_mods, ["--module-source=" + name for name in as_names])
            with mock.patch.dict(os.environ, {"COMSPEC": "cmd.exe"}, clear=True), \
                    mock.patch.object(subprocess, "run") as run:
                route(work, mods, as_mods)
            run.assert_called_once_with(
                ["cmd.exe", "/d", "/c", r"tests\windows-native.cmd", "--validated-live-modules"],
                cwd=work, env={
                    "COMSPEC": "cmd.exe",
                    "ZINCAR_TEST_LIVE_RAW_MODULES": " ".join(mods),
                    "ZINCAR_TEST_LIVE_CLI_MODULES": " ".join("--module-source " + name for name in names),
                    "ZINCAR_TEST_LIVE_AS_CLI_MODULES": " ".join("--module-source " + name for name in as_names),
                    "ZINCAR_TEST_LIVE_AS_RAW_MODULES": " ".join(as_mods)},
                check=True)

    # Portable control-flow coverage: stub only host/audit and the native builds.
    # The hosted Windows recovery lane independently runs the real executables.
    def test_public_install_without_artifact_result_publishes_all_tools(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            (root / "bootstrap.lock").write_text("legacy route fixture")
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

    def test_native_source_install_uses_verified_export_and_publishes_complete_pair(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            payload = {"zincar1.exe": b"compiler", "zincar-as.exe": b"assembler",
                       "zincar-jit.exe": b"runner"}

            def build(args, *, cwd, check):
                self.assertEqual(args[:4], ["pwsh", "-NoProfile", "-File",
                                            str(root / "tools/bootstrap.ps1")])
                self.assertEqual(args[4], "-Toolchain")
                self.assertEqual(cwd, root)
                self.assertTrue(check)
                pair = Path(args[5])
                pair.mkdir()
                for name in ("zincar1.exe", "zincar-as.exe"):
                    (pair / name).write_bytes(payload[name])

            runner = mock.Mock(return_value=payload["zincar-jit.exe"])
            main = BOOTSTRAP["main"]
            with mock.patch.dict(main.__globals__, {
                "ROOT": root, "host_target": lambda: "windows-x86_64",
                "audit_anchors": mock.Mock(side_effect=AssertionError("native install used old audit")),
                "stage_sources": mock.Mock(side_effect=AssertionError("native install staged old inputs")),
                "subprocess": mock.Mock(run=mock.Mock(side_effect=build),
                                        CalledProcessError=subprocess.CalledProcessError),
                "build_windows_jit": runner,
            }):
                self.assertEqual(main(["--install"]), 0)
            runner.assert_called_once()
            self.assertEqual(runner.call_args.kwargs["source_root"], root)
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


def prove_native_predecessor():
    """Exercise a real local producer and consumer; never publish an artifact."""
    target = BOOTSTRAP["host_target"]()
    if target not in ("linux-x86_64", "macos-aarch64", "macos-x86_64", "windows-x86_64"):
        raise ValueError("native predecessor proof requires a supported host")
    with tempfile.TemporaryDirectory(prefix="zincar-native-proof-") as tmp:
        parent = Path(tmp).resolve()
        def clone(source, name):
            dest = parent / name
            subprocess.run(["git", "-c", "core.autocrlf=false", "clone", "--local",
                            "--no-hardlinks", "--quiet", str(source), str(dest)], check=True)
            subprocess.run(["git", "remote", "remove", "origin"], cwd=dest, check=True)
            return dest

        def commit(root, message):
            subprocess.run(["git", "-c", "user.name=Bootstrap Test",
                            "-c", "user.email=bootstrap-test@example.invalid",
                            "commit", "--quiet", "-m", message], cwd=root, check=True)
            return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root,
                                           text=True).strip()

        producer = clone(ROOT, "producer")
        # Historical inputs are excluded only in this isolated migration fixture.
        if (producer / "bootstrap.lock").is_file():
            old = sorted(p.relative_to(producer).as_posix()
                         for p in (producer / "bootstrap").glob("20*") if p.is_dir())
            subprocess.run(["git", "rm", "-q", "-r", "bootstrap.lock", *old],
                           cwd=producer, check=True)
            base = commit(producer, "test(bootstrap): isolate native source root")
        else:
            base = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=producer,
                                           text=True).strip()
        verifier = clone(producer, "verifier")
        current = clone(producer, "current")
        with (current / "examples/fib.zcr").open("ab") as stream:
            stream.write(b"\n")
        subprocess.run(["git", "add", "examples/fib.zcr"], cwd=current, check=True)
        head = commit(current, "test(bootstrap): rebuild a different source revision")
        installed = None if target == "windows-x86_64" else clone(current, "installed")
        extra = clone(current, "extra") if target == "linux-x86_64" else None

        # This is a private fixture, not an upstream-main producer run.
        # Discard Actions run identity for local subprocess acceptance only.
        env = {k: v for k, v in os.environ.items()
               if not k.startswith(("GITHUB_", "ACTIONS_"))}
        py = [sys.executable, "-I", "-B"]
        artifact = parent / "artifact"
        subprocess.run([*py, "-c",
                        "import runpy,sys;from pathlib import Path;"
                        "p=Path(sys.argv[1]);m=runpy.run_path('tools/ci_anchor_producer.py');"
                        "proof=runpy.run_path('tools/anchor_artifact.py');"
                        "m['produce_native'](proof,sys.argv[2],sys.argv[3],p,p/'artifact')",
                        str(parent), target, base], cwd=producer, env=env, check=True)
        archive = parent / "local-proof.zip"
        with zipfile.ZipFile(archive, "w") as handle:
            for path in sorted(artifact.iterdir()):
                handle.write(path, path.name)
        args = [*py, "tools/ci_fast_posix.py", "--archive", str(archive),
                "--archive-sha256", MODE["sha"](archive.read_bytes()),
                "--manifest-sha256", MODE["sha"]((artifact / "manifest.json").read_bytes()),
                "--source-root", str(current), "--strict-root", str(current),
                "--base-sha", base, "--jobs", "4" if extra is not None else "2"]
        if installed is not None:
            args += ["--installed-root", str(installed)]
        if extra is not None:
            args += ["--extra-root", str(extra)]
        subprocess.run(args, cwd=verifier, env=env, check=True)
        print(f"NATIVE PREDECESSOR LOCAL PROOF PASS: {target}; {base} -> {head}")


if __name__ == "__main__":
    if sys.argv[1:] == ["--native-proof"]:
        prove_native_predecessor()
    else:
        unittest.main()
