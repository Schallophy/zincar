"""Windows installation contract. Run: python -I -B tests/windows_install.py.

All writes go to disposable directories. Publication fault tests also run
on POSIX; actual cmd.exe and compiler execution require native Windows x64.
"""
import contextlib
import hashlib
import io
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BOOT = runpy.run_path(str(ROOT / "tools/bootstrap.py"))
TOOLS = ("zincar1.exe", "zincar-as.exe")
INSTALLED_TOOLS = (*TOOLS, "zincar-jit.exe")


def key(pair):
    return hashlib.sha256(b"".join(hashlib.sha256(data).digest() for data in pair)).hexdigest()


def stage_install_checkout(root):
    if (ROOT / "bootstrap.lock").exists():
        BOOT["stage_sources"](root, windows=True)
        return
    # The shared native installer test stages exactly the current source
    # directories; the historical seed and snapshot tree are not inputs.
    root.rmdir()  # the worker supplies a new, empty directory
    stage = runpy.run_path(str(ROOT / "tests/jit.py"))["stage_checkout"]
    stage(root)
    for name in ("LICENSE", "README.md", "tests/windows-native.cmd",
                 "tests/windows_probe.zcr", "tests/windows_dir.zcr",
                 "tests/fixtures/large-pe.s"):
        out = root / name
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(ROOT / name, out)


class ToolHandoff(unittest.TestCase):
    @unittest.skipUnless((ROOT / "bootstrap.lock").exists(),
                         "historical wrapped handoff is not part of the native root")
    def test_wrapped_then_native(self):
        # Exercise the staged handoff even on POSIX. Only record commands;
        # the Windows checkout test below still runs the actual toolchain.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            BOOT["stage_sources"](root, windows=True)
            stage = runpy.run_path(str(root / "tools/windows_cold.py"))["native_stage"]
            target = "--target=windows-x86_64"

            def modules(name):
                return ["--module-source=" + line for line in
                        (root / "compiler" / name).read_text(encoding="ascii").splitlines()]

            as_modules, main_modules = modules("as.modules"), modules("main.modules")
            with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run, \
                    mock.patch("builtins.print"):
                wrapped = ("prev.exe", "old-as.exe")
                first = stage("first", root, "compiler/", wrapped, True)
                self.assertEqual([c.args[0] for c in run.call_args_list], [
                    [wrapped[0], "compiler/as.zcr", target, *as_modules],
                    [wrapped[1], "native-stage.cas", target],
                    [wrapped[0], "compiler/main.zcr", target, *main_modules],
                    [first[1], "native-stage.cas", target],
                ])
                run.reset_mock()
                stage("next", root, "compiler/", first, False)
                self.assertEqual([c.args[0] for c in run.call_args_list if c.args[0][0] == first[0]], [
                    [first[0], "examples/hello.zcr", target, "--stack=compiler"],
                    [first[0], "compiler/as.zcr", target, "--stack=compiler", *as_modules],
                    [first[0], "compiler/main.zcr", target, "--stack=compiler", *main_modules],
                ])

    def test_only_usage_exit_selects_legacy(self):
        flags = runpy.run_path(str(ROOT / "tools/tool_policy.py"))["tool_stack_args"]
        with mock.patch("subprocess.run") as probe:
            for code in (2, 1, -9, 126):
                probe.return_value = subprocess.CompletedProcess(["test.exe"], code)
                if code == 2:
                    self.assertEqual(flags("test.exe", "--target=windows-x86_64", wrapped=False), [])
                else:
                    with self.assertRaises(subprocess.CalledProcessError):
                        flags("test.exe", "--target=windows-x86_64", wrapped=False)


    def test_live_tools_choose_the_target_generation_profile(self):
        policy = runpy.run_path(str(ROOT / "tools/tool_policy.py"))
        flags = policy["tool_stack_args"]
        target = "--target=windows-x86_64"
        with mock.patch("subprocess.run") as probe:
            probe.return_value = subprocess.CompletedProcess(["test.exe"], 0)
            self.assertEqual(flags("test.exe", target, wrapped=False, live=True),
                             [f"--stack={policy['live_stack_mib']()}MiB"])
            self.assertEqual(probe.call_args.args[0][-1], "--stack=compiler")
            probe.return_value = subprocess.CompletedProcess(["test.exe"], 2)
            with self.assertRaises(subprocess.CalledProcessError):
                flags("test.exe", target, wrapped=False, live=True)
        with self.assertRaises(ValueError):
            flags("test.exe", target, wrapped=True, live=True)


class CorePaths(unittest.TestCase):
    def test_output_with_an_alias_checkout_root(self):
        output = runpy.run_path(str(ROOT / "tests/core_acceptance.py"))["checkout_output"]
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            checkout = parent / "actual checkout"
            fixture = checkout / "native acceptance"
            fixture.mkdir(parents=True)
            alias = parent / "alias"
            try:
                alias.symlink_to(checkout.resolve(), target_is_directory=True)
            except (OSError, NotImplementedError) as exc:
                self.skipTest(f"directory symlinks unavailable: {exc}")
            self.assertEqual(output(alias, fixture / "probe.exe"),
                             Path("native acceptance") / "probe.exe")

    def test_output_outside_checkout_is_rejected(self):
        output = runpy.run_path(str(ROOT / "tests/core_acceptance.py"))["checkout_output"]
        with tempfile.TemporaryDirectory() as tmp:
            checkout = Path(tmp) / "checkout"
            checkout.mkdir()
            with self.assertRaises(ValueError):
                output(checkout, checkout.parent / "probe.exe")


class Publication(unittest.TestCase):
    def test_commit_and_recovery(self):
        publish = BOOT["publish_windows"]
        with tempfile.TemporaryDirectory() as tmp:
            cache = Path(tmp).resolve() / ".build/windows-x86_64"
            current = cache / "current"
            old = (b"compiler A", b"assembler A")
            new = (b"compiler B", b"assembler B")
            before = publish(cache, *old)
            self.assertEqual(before.name, key(old))
            self.assertEqual(publish(cache, *old), before)
            # Replacing a locked pointer can fail on Windows. No reader may
            # observe a mixture, even with a complete new directory present.
            with mock.patch("os.replace", side_effect=PermissionError("busy")):
                with self.assertRaises(PermissionError):
                    publish(cache, *new)
            self.assertEqual(current.read_text().strip(), key(old))
            self.assertFalse(list(cache.glob(".current-*")))
            after = publish(cache, *new)
            self.assertEqual(current.read_text().strip(), key(new))
            self.assertEqual(tuple((before / name).read_bytes() for name in TOOLS), old)
            self.assertEqual(tuple((after / name).read_bytes() for name in TOOLS), new)
            # Refuse a torn or damaged existing generation instead of
            # reactivating it just because its path has the right name.
            (before / TOOLS[1]).write_bytes(b"wrong assembler")
            with self.assertRaises(ValueError):
                publish(cache, *old)
            self.assertEqual(current.read_text().strip(), key(new))

    @unittest.skipUnless(sys.platform == "win32", "requires Windows x64")
    def test_checkout(self):
        parallel = os.environ.get("ZINCAR_WINDOWS_INSTALL_SERIAL") != "1"
        workers = runpy.run_path(str(ROOT / "tests/windows_install_workers.py"))
        with workers["scratch"]() as root, workers["scratch"]() as native:
            stage_install_checkout(root)
            cache = root / ".build/windows-x86_64"
            current = cache / "current"
            install = [sys.executable, "-I", "-B", "tools/bootstrap.py", "--install"]
            self.assertFalse(current.exists())
            t0 = perf_counter()
            subprocess.run(install, cwd=root, check=True)
            print(f"WINDOWS INSTALL PASS initial source install ({perf_counter()-t0:.3f}s)", flush=True)
            tag = current.read_text().strip()
            installed = tuple((cache / tag / name).read_bytes() for name in INSTALLED_TOOLS)
            self.assertEqual(key(installed), tag)
            self.assertFalse(any((root / "bin" / name).exists() for name in INSTALLED_TOOLS))
            if not (root / "bootstrap.lock").exists():
                # The independent source root has already converged. Exercise all
                # existing live policy gates with that exact verified installation,
                # not a historical predecessor or a separately rebuilt pair.
                generation = cache / tag
                for gate in ("capacity_gate.py", "stack_gate.py", "frame_gate.py", "guard_gate.py"):
                    subprocess.run([sys.executable, "-I", "-B", str(ROOT / "tools" / gate),
                                    "windows-x86_64", str(generation / TOOLS[0]),
                                    str(generation / TOOLS[1])], cwd=root, check=True)
                self.assertEqual(tuple((generation / name).read_bytes() for name in INSTALLED_TOOLS),
                                 installed)
                print("NATIVE TRUST PASS: Windows current installation and four live policy gates",
                      flush=True)

            # Native selector/JIT probes mutate the installed generation; they
            # cannot share it with core, cache, and the later recovery checks.
            stage_install_checkout(native)
            native_cache = native / ".build/windows-x86_64"
            self.assertFalse((native_cache / "current").exists())
            copied = BOOT["publish_windows"](native_cache, *installed)
            self.assertEqual(copied.name, tag)
            self.assertEqual(tuple((copied / name).read_bytes() for name in INSTALLED_TOOLS), installed)

            workers["run_lanes"](Path(__file__).resolve(), {"core": root, "native": native},
                                 parallel=parallel)
            t0 = perf_counter()
            self.verify_recovery(root)
            print(f"WINDOWS INSTALL PASS original installation recovery ({perf_counter()-t0:.3f}s)",
                  flush=True)

    def verify_installed(self, root, role):
        self.assertIn(role, ("core", "native"))
        cache = root / ".build/windows-x86_64"
        current = cache / "current"
        system32 = Path(os.environ["SystemRoot"]) / "System32"
        cmd = [system32 / "cmd.exe", "/d", "/v:off", "/c", r"bin\zincar.cmd", "build"]
        env = dict(os.environ, PATH=str(system32))
        hello = ["examples/hello.zcr", "--raw", "-o", "installed hello.exe"]

        def build():
            subprocess.run([*cmd, *hello], cwd=root, env=env, check=True)
            return subprocess.check_output([root / hello[-1]], cwd=root, env=env)

        tag = current.read_text().strip()
        installed = tuple((cache / tag / name).read_bytes() for name in INSTALLED_TOOLS)
        self.assertEqual(key(installed), tag)
        self.assertFalse(any((root / "bin" / name).exists() for name in INSTALLED_TOOLS))
        expected = b'hello, zincar\n1 + 1 = 2\nzcr_strlen("abcd") = 4\n'

        if role == "core":
            self.assertEqual(build(), expected)
            path = root / hello[-1]
            published = path.read_bytes()
            self.assertFalse([p for p in root.glob(path.name + ".*") if p.suffix != ".zincar-cache"])

            # A failing compile must clean up its assembly and preserve the
            # last runnable image; the normal driver does not need an SDK.
            (root / "broken.zcr").write_text("fn main() i64 { return missing; }\n")
            bad = subprocess.run([*cmd, "broken.zcr", "-o", path.name],
                                 cwd=root, env=env, capture_output=True)
            self.assertNotEqual(bad.returncode, 0)
            self.assertIn(b"undefined variable missing", bad.stderr)
            self.assertEqual(path.read_bytes(), published)
            self.assertFalse([p for p in root.glob(path.name + ".*") if p.suffix != ".zincar-cache"])

            # Native public CLI, pinned installation, child PATH contains no Python.
            app = root / "cache app !"
            app.mkdir()
            source = app / "main !.zcr"
            leaf = app / "leaf !.zcr"
            image = app / "program !.exe"
            stamp = image.with_name(image.name + ".zincar-cache")
            source.write_bytes(b'include "leaf !.zcr";\nfn main() i64 { return value(); }\n')
            leaf.write_bytes(b'fn value() i64 { return 42; }\n')
            cache_args = [*cmd, str(source.relative_to(root)), "-o", str(image.relative_to(root))]

            def cached_build(hit, code, *flags):
                result = subprocess.run([*cache_args, *flags], cwd=root, env=env,
                                        capture_output=True, check=True)
                self.assertEqual(b"is up to date" in result.stdout, hit)
                self.assertEqual(subprocess.run([image], cwd=root, env=env).returncode, code)
                self.assertTrue(stamp.is_file())
                self.assertFalse([p for p in app.glob(image.name + ".*") if p != stamp])

            cached_build(False, 42)
            initial = image.stat().st_mtime_ns
            cached_build(True, 42)
            cached_build(True, 42, "--safe")
            self.assertEqual(image.stat().st_mtime_ns, initial)
            leaf_time = leaf.stat()
            leaf.write_bytes(leaf.read_bytes().replace(b"42", b"44"))
            os.utime(leaf, ns=(leaf_time.st_atime_ns, leaf_time.st_mtime_ns))
            self.assertEqual(leaf.stat().st_mtime_ns, leaf_time.st_mtime_ns)
            cached_build(False, 44)
            cached_build(True, 44)
            cached_build(True, 44, "--safe")
            stamp.write_bytes(b"incomplete")
            cached_build(False, 44, "--safe")
            image.write_bytes(published)
            cached_build(False, 44, "--safe")
            cached_build(True, 44, "--safe")
            cached_build(False, 44, "--raw")
            cached_build(True, 44, "--raw")
            cached_build(False, 44)
            cached_build(True, 44, "--safe")

            legacy = root / "legacy-raw.zcr"
            legacy.write_bytes(b"fn main() i64 { let storage = alloc(8); return 42; }\n")
            raw_image = root / "legacy-raw.exe"
            raw_args = [*cmd, legacy.name, "-o", raw_image.name, "--raw", "--opt"]
            subprocess.run(raw_args, cwd=root, env=env, check=True)
            raw_stamp = raw_image.with_name(raw_image.name + ".zincar-cache")
            before = (raw_image.read_bytes(), raw_stamp.read_bytes())
            self.assertEqual(subprocess.run([raw_image], cwd=root, env=env).returncode, 42)
            for mode in ((), ("--safe",)):
                checked = subprocess.run([*raw_args[:-2], *mode, "--opt"],
                                         cwd=root, env=env, capture_output=True)
                self.assertEqual(checked.returncode, 1)
                self.assertIn(b"requires an unsafe context", checked.stderr)
                self.assertEqual((raw_image.read_bytes(), raw_stamp.read_bytes()), before)

            # Keep the frame header and one complete record, simulating a
            # short write at a record boundary rather than an invalid header.
            header, record, key_bytes = 40, 1024 + 32, 64
            valid = stamp.read_bytes()
            self.assertGreater(len(valid), key_bytes + header + record)
            stamp.write_bytes(valid[:key_bytes + header + record])
            cached_build(False, 44, "--safe")
            cached_build(True, 44, "--safe")

            cc, az = (cache / tag / name for name in TOOLS)
            receipt = app / "short !.receipt"
            args = [cc, source.relative_to(root).as_posix(), "--target=windows-x86_64",
                    "--emit=coff-asm", f"--source-receipt={receipt}", "--safe"]
            subprocess.run(args, stdout=subprocess.DEVNULL, cwd=root, env=env, check=True)
            data = receipt.read_bytes()
            self.assertGreater(len(data), header + record)
            receipt.write_bytes(data[:header + record])
            stamp.unlink()
            rejected = subprocess.run([cc, "--win-cache-seal", image, stamp, receipt, az, tag,
                                       str(root) + ".", source.relative_to(root).as_posix(), "--safe"],
                                      cwd=root, env=env)
            self.assertEqual(rejected.returncode, 3)
            self.assertFalse(stamp.exists())
            cached_build(False, 44, "--safe")
            cached_build(True, 44, "--safe")
            print("PASS: Windows installed cache: restored mtime, options, malformed stamp and replacement PE")

            # Keep each file below 512 KiB, but exceed the former aggregate
            # ceiling through real retained source text, not comment padding.
            row = b" " * 4000 + b"0;\n"
            paths = [app / f"part {i} !.zcr" for i in range(3)]
            for i, part in enumerate(paths):
                part.write_bytes(f"fn part{i}() {{\n".encode("ascii") + row * 55 + b"}")
            source.write_bytes(b"".join(f'include "{part.name}";\n'.encode("ascii")
                                        for part in paths) +
                               b"fn main() i64 { return 42; }")
            cached_build(False, 42, "--safe")
            cached_build(True, 42, "--safe")
            print("PASS: Windows installed cache: >512 KiB expanded graph executes and reuses its framed stamp")

            # Match the same published bytes against the explicitly selected
            # shared assembly route through the freshly installed tool pair.
            compiler, assembler = (cache / tag / name for name in TOOLS)
            assembler_stdin = runpy.run_path(str(ROOT / "tests/assembler_stdin.py"))
            assembler_stdin["exercise"](assembler, cwd=root, env=env)
            assembler_stdin["exercise_memory"](compiler, "windows-x86_64", cwd=root, env=env)
            subprocess.run(
                [sys.executable, "-I", "-B", ROOT / "tests/array_ownership.py",
                 compiler, assembler, "windows-x86_64"],
                cwd=root, env=env, check=True,
            )
            cp = subprocess.run([compiler, hello[0], "--target=windows-x86_64", "--emit=coff-asm"],
                                cwd=root, env=env, capture_output=True, check=True)
            self.assertTrue(cp.stdout.startswith(b".intel_syntax noprefix\n"))
            (root / "comparison.s").write_bytes(cp.stdout)
            ap = subprocess.run([assembler, "comparison.s", "--target=windows-x86_64"],
                                cwd=root, env=env, capture_output=True, check=True)
            self.assertEqual(published, ap.stdout)

            # Validate a real program with a named import, stdin and files
            # using the same installed pair, not a prebuilt Windows kit.
            example = Path("experiments/real-project")
            (root / example).mkdir(parents=True)
            for name in ("zjq.zcr", "zjsonlint.zcr", "jsonparse.zcr", "jsonchars.zcr"):
                shutil.copyfile(ROOT / example / name, root / example / name)
            exe = root / "installed zjq.exe"
            zjq_modules = ("experiments/real-project/jsonparse.zcr",
                           "experiments/real-project/jsonchars.zcr")
            zjq_module_flags = [arg for module in zjq_modules
                                for arg in ("--module-source", module)]
            subprocess.run([*cmd, (example / "zjq.zcr").as_posix(), "--raw",
                            *zjq_module_flags, "-o", exe.name],
                           cwd=root, env=env, check=True)
            smoke = runpy.run_path(str(ROOT / "tests/zjq_smoke.py"))
            smoke["exercise"](exe, root, root, "Windows source installation", env=env)
            lint = root / "installed zjsonlint.exe"
            smoke["assert_checked_build"](cmd, root, root, "Windows source installation", env=env)
            smoke["checked_build"](cmd, (example / "zjsonlint.zcr").as_posix(), lint.name, root,
                                   env=env, modules=zjq_modules)
            smoke["exercise_lint"](lint, root, root, "Windows source installation", env=env)

            # The installed cmd resolves logical imports from its kit,
            # even when the project path has spaces and an exclamation mark.
            std_src = root / "logical ! standard.zcr"
            std_src.write_text(
                'use std.option\nuse std.result\n'
                'fn main() i64 { if (option::is_some(option::some(42))) { return 42; } return 44; }\n',
                encoding="ascii")
            std_out = root / "logical ! standard.exe"
            std_args = [*cmd, std_src.name, "-o", std_out.name, "--safe"]

            def std_build(hit, code):
                result = subprocess.run(std_args, cwd=root, env=env, capture_output=True, check=True)
                self.assertEqual(b"is up to date" in result.stdout, hit)
                self.assertEqual(subprocess.run([std_out], cwd=root, env=env).returncode, code)

            std_build(False, 42)
            std_build(True, 42)
            option_src = root / "lib/option.zcr"
            option_text = option_src.read_bytes()
            option_stat = option_src.stat()
            edited = option_text.replace(b"return true;", b"return false;", 1)
            self.assertNotEqual(option_text, edited)
            try:
                option_src.write_bytes(edited)
                os.utime(option_src, ns=(option_stat.st_atime_ns, option_stat.st_mtime_ns))
                std_build(False, 44)
                std_build(True, 44)
            finally:
                option_src.write_bytes(option_text)
                os.utime(option_src, ns=(option_stat.st_atime_ns, option_stat.st_mtime_ns))
            std_build(False, 42)
            print("PASS: Windows installed logical import cache: consumed library contents checked")

            core = runpy.run_path(str(ROOT / "tests/core_acceptance.py"))
            for source in core["windows_sources"]():
                (root / source).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / source, root / source)
            generation = cache / current.read_text().strip()
            core["run_core"](root, cmd[:-1], env=env, compiler=generation / "zincar1.exe", workers=2)

            return

        runpy.run_path(str(ROOT / "tests/jit_windows.py"))["exercise"](root, cache / tag, env)
        runpy.run_path(str(ROOT / "tests/jit_windows.py"))["exercise_native_driver"](
            root, cache / tag, env)
        # A previously installed two-tool generation still builds, and
        # run explains how to add the missing installed JIT component.
        try:
            older = BOOT["publish_windows"](cache.resolve(), *installed[:2])
            self.assertEqual(older.name, key(installed[:2]))
            self.assertEqual(build(), expected)
            absent = subprocess.run([*cmd[:-1], "run", "examples/hello.zcr"],
                                    cwd=root, env=env, capture_output=True, timeout=30)
            self.assertNotEqual(absent.returncode, 0)
            self.assertIn(b"--install", absent.stderr)
        finally:
            current.write_bytes((tag + "\r\n").encode("ascii"))

        # A legal hash need not contain f or begin with a specific
        # digit. Exercise the selector with known complete copies of the
        # installed pair under deterministic names, then restore current.
        saved = current.read_bytes()
        try:
            for alias in (
                "0ab3e86c28b8dbaaea23a92dd33de2874dd3e594166cede53d625ba436220ddb",
                "1" * 64,
            ):
                with self.subTest(selector_tag=alias):
                    if alias != tag:
                        shutil.copytree(cache / tag, cache / alias)
                    current.write_bytes(alias.encode("ascii") + b"\r\n")
                    self.assertEqual(build(), expected)
        finally:
            current.write_bytes(saved)

        cc = cache / tag / TOOLS[0]
        # Populate the same installed-source IR fixtures in this independent tree.
        core = runpy.run_path(str(ROOT / "tests/core_acceptance.py"))
        for source in core["windows_sources"]():
            (root / source).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / source, root / source)

        sb = runpy.run_path(str(ROOT / "tests/safe_buffer.py"))
        sb["check_rejections"](root, [str(cc), "--target=windows-x86_64"],
                               raw_compiler=True, cwd=root, env=env)
        for fixture in ("safe-buffer.zcr", "slice-u16.zcr"):
            sb["run_ir"](root, cc, root / "tests/fixtures" / fixture, root,
                         target="windows-x86_64", env=env)
        print("PASS: Windows installed slice_copy native, IR and rejection cases")

        bw = runpy.run_path(str(ROOT / "tests/borrow.py"))
        bw["check_rejections"](root, [str(cc), "--target=windows-x86_64"],
                               raw_compiler=True, cwd=root, env=env)
        for fixture in ("borrow-mut.zcr", "borrow-try.zcr"):
            bw["run_ir"](root, cc, root / "tests/fixtures" / fixture, root,
                         target="windows-x86_64", env=env)
        for flags in ((), ("--opt",)):
            bw["run_ir"](root, cc, root / "tests/fixtures/borrow-fields.zcr", root,
                         target="windows-x86_64", env=env, flags=flags)
        bw["check_field_shape"](root, cc, root, target="windows-x86_64", env=env)
        print("PASS: Windows installed mutable borrow native, IR and rejection cases")

        def verify_native_f64():
            for name, argv, expected in (("typed", ["one", "two"], 42),
                                           ("win64_words", ["one", "two"], 58)):
                fp_src = root / "f64-smoke.zcr"
                fp_exe = root / "f64-smoke.exe"
                shutil.copyfile(ROOT / "tests/fixtures/f64" / (name + ".zcr"), fp_src)
                for opt in ([], ["--opt"]):
                    fp_build_args = [*cmd[:-1], "build", fp_src.name, "-o", fp_exe.name, "--safe", *opt]
                    subprocess.run(fp_build_args, cwd=root, env=env, capture_output=True, check=True)
                    result = subprocess.run([fp_exe, *argv], cwd=root, env=env, capture_output=True)
                    self.assertEqual((result.returncode, result.stdout, result.stderr), (expected, b"", b""), result)
            fp_src.write_bytes(b"fn main() i64{let p:u64=9218868437227405312;return i64_from_f64(f64_from_bits(p));}")
            for opt in ([], ["--opt"]):
                subprocess.run([*cmd[:-1], "build", fp_src.name, "-o", fp_exe.name, "--safe", *opt],
                               cwd=root, env=env, capture_output=True, check=True)
                result = subprocess.run([fp_exe], cwd=root, env=env, capture_output=True)
                self.assertEqual(result.returncode, 1, result)
                self.assertIn(b"i64_from_f64 out of range", result.stderr)
            print("PASS: Windows source-installed native f64: registers, overflow slots, IEEE, and trapping")

        verify_native_f64()

        def verify_native_f32():
            for name, argv, expected in (("typed", [], 42),
                                           ("win64_words", ["one", "two"], 58)):
                fp_src = root / "f32-smoke.zcr"
                fp_exe = root / "f32-smoke.exe"
                shutil.copyfile(ROOT / "tests/fixtures/f32" / (name + ".zcr"), fp_src)
                for opt in ([], ["--opt"]):
                    subprocess.run([*cmd[:-1], "build", fp_src.name, "-o", fp_exe.name,
                                    "--safe", *opt],
                                   cwd=root, env=env, capture_output=True, check=True)
                    result = subprocess.run([fp_exe, *argv], cwd=root, env=env,
                                            capture_output=True)
                    self.assertEqual((result.returncode, result.stdout, result.stderr),
                                     (expected, b"", b""), result)
            for name in ("trap_nan", "trap_pos_overflow", "trap_neg_overflow", "trap_inf"):
                fp_src = root / "f32-trap.zcr"
                fp_exe = root / "f32-trap.exe"
                shutil.copyfile(ROOT / "tests/fixtures/f32" / (name + ".zcr"), fp_src)
                for opt in ([], ["--opt"]):
                    subprocess.run([*cmd[:-1], "build", fp_src.name, "-o", fp_exe.name,
                                    "--safe", *opt],
                                   cwd=root, env=env, capture_output=True, check=True)
                    result = subprocess.run([fp_exe], cwd=root, env=env, capture_output=True)
                    self.assertEqual(result.returncode, 1, result)
                    self.assertIn(b"i64_from_f32 out of range", result.stderr)
            print("PASS: Windows source-installed native f32: registers, overflow slots, IEEE, and trapping")

        verify_native_f32()

        def verify_llvm_float():
            clang_exe = shutil.which("clang.exe") or str(
                Path(os.environ["ProgramFiles"]) / "LLVM" / "bin" / "clang.exe")
            cc_path = cache / tag / TOOLS[0]
            stdlib = "--stdlib-root=" + (root / "lib").as_posix()
            cases = (
                ("f64-llvm-typed", "tests/fixtures/f64/typed.zcr", ["one", "two"], 42, b"", ()),
                ("f32-llvm-typed", "tests/fixtures/f32/typed.zcr", [], 42, b"", ()),
                ("f32-llvm-fstring", "tests/fixtures/fstring_f32.zcr", [], 42, None, ()),
                ("transcend-llvm-bits", "tests/fixtures/transcend_bits.zcr", [], 42, b"",
                 ("--module-source=lib/transcend.zcr",)),
            )
            for name, rel, args, expected, want_stdout, extra in cases:
                src = root / "llvm-float.zcr"
                shutil.copyfile(ROOT / rel, src)
                for opt in ([], ["--opt"]):
                    tag_name = name + ("-opt" if opt else "")
                    ll = root / (tag_name + ".ll")
                    exe = root / (tag_name + ".exe")
                    with ll.open("wb") as fh:
                        subprocess.run([str(cc_path), src.name, "--target=windows-x86_64",
                                        "--emit=llvm", "--safe", stdlib, *extra, *opt],
                                       cwd=root, env=env, stdout=fh, check=True)
                    subprocess.run([clang_exe, "--target=x86_64-pc-windows-msvc",
                                    "-O2" if opt else "-O0", "-fuse-ld=lld",
                                    "-Wno-override-module", ll.name, "-o", exe.name],
                                   cwd=root, env=env, capture_output=True, check=True)
                    result = subprocess.run([exe, *args], cwd=root, env=env, capture_output=True)
                    output = want_stdout
                    if want_stdout is None:
                        output = (
                            b"0.33333334\n4.2\n-0 inf -inf nan\n"
                            b"3.4028235e+38 -3.4028235e+38 1e-45\n10000\n"
                            b"bits=1065353216 back=1\nhalf=0.5 paren=9\n"
                            b"0.0001 1e-05 100000000\n"
                            b"-1.28031695e-36 -0.000106920765\n"
                            b"{x}=1\nABorder=1:1:0.5\n"
                            b"0.33333334 0.5\n"
                        )
                    self.assertEqual((result.returncode, result.stdout, result.stderr),
                                     (expected, output, b""), result)
            for trap_name in ("trap_nan", "trap_pos_overflow", "trap_neg_overflow", "trap_inf"):
                src = root / "llvm-float-trap.zcr"
                shutil.copyfile(ROOT / "tests/fixtures/f32" / (trap_name + ".zcr"), src)
                ll = root / (trap_name + "-llvm.ll")
                exe = root / (trap_name + "-llvm.exe")
                with ll.open("wb") as fh:
                    subprocess.run([str(cc_path), src.name, "--target=windows-x86_64",
                                    "--emit=llvm", "--safe", stdlib, "--opt"],
                                   cwd=root, env=env, stdout=fh, check=True)
                subprocess.run([clang_exe, "--target=x86_64-pc-windows-msvc", "-O2",
                                "-fuse-ld=lld", "-Wno-override-module", ll.name, "-o", exe.name],
                               cwd=root, env=env, capture_output=True, check=True)
                result = subprocess.run([exe], cwd=root, env=env, capture_output=True)
                self.assertEqual(result.returncode, 1, result)
                self.assertIn(b"i64_from_f32 out of range", result.stderr)
            print("PASS: Windows source-installed LLVM f64/f32: typed, traps/edges, default/opt, stdio")

        verify_llvm_float()

        if os.environ.get("ZINCAR_TEST_COFF") == "1":
            coff = runpy.run_path(str(ROOT / "tests/coff_asm_compat.py"))
            coff["verify"](root, cache / tag / TOOLS[0], cache / tag / TOOLS[1])
            hosted = runpy.run_path(str(ROOT / "tests/c_abi_windows.py"))
            hosted["verify"](root, ROOT / "tests/fixtures/c-abi",
                             [*cmd[:-1], "emit-c-abi"], env)
            strings = runpy.run_path(str(ROOT / "tests/c_abi_strings.py"))
            clang_exe = shutil.which("clang.exe") or str(
                Path(os.environ["ProgramFiles"]) / "LLVM" / "bin" / "clang.exe")
            with tempfile.TemporaryDirectory(prefix="zincar-c-abi-strings-win-") as sdir:
                strings["verify"](root, Path(sdir), [*cmd[:-1], "emit-c-abi"],
                                  "windows-x86_64", clang_exe,
                                  ["--target=x86_64-pc-windows-msvc"],
                                  cwd=root, env=env,
                                  fixtures=ROOT / "tests/fixtures/c-abi")


    def verify_recovery(self, root, *, source_rebuild=True):
        self.assertTrue((root / "installed hello.exe").is_file())
        cache = root / ".build/windows-x86_64"
        current = cache / "current"
        install = [sys.executable, "-I", "-B", "tools/bootstrap.py", "--install"]
        system32 = Path(os.environ["SystemRoot"]) / "System32"
        cmd = [system32 / "cmd.exe", "/d", "/v:off", "/c", r"bin\zincar.cmd", "build"]
        env = dict(os.environ, PATH=str(system32))
        hello = ["examples/hello.zcr", "--raw", "-o", "installed hello.exe"]

        def build():
            subprocess.run([*cmd, *hello], cwd=root, env=env, check=True)
            return subprocess.check_output([root / hello[-1]], cwd=root, env=env)

        tag = current.read_text().strip()
        prior = (root / hello[-1]).read_bytes()
        expected = b'hello, zincar\n1 + 1 = 2\nzcr_strlen("abcd") = 4\n'
        historical = (root / "bootstrap.lock").exists()
        if historical:
            seed = root / "seed/main.zcr"
            original = seed.read_bytes()
            edited = original + b"\n"
            diagnostic = b"bootstrap seed pin mismatch: seed/main.zcr"
        else:
            # The native root pins the literal initial image before executing it.
            # A damaged initial byte must be rejected, never published.
            seed = root / "bootstrap/native/root/windows-x86_64/hex0.hex"
            original = seed.read_bytes()
            edited = original.replace(b"4d 5a ", b"4c 5a ", 1)
            self.assertNotEqual(original, edited)
            diagnostic = b"Unexpected Windows hex0 root"
        try:
            seed.write_bytes(edited)
            rejected = subprocess.run(install, cwd=root, stdout=subprocess.PIPE,
                                      stderr=subprocess.STDOUT)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn(diagnostic, rejected.stdout)
            self.assertNotIn(b"Installed verified Windows tools", rejected.stdout)
            if historical:
                self.assertNotIn(b"Building seed from Python seed", rejected.stdout)
            self.assertEqual(current.read_text().strip(), tag)
            self.assertEqual(build(), expected)
            self.assertEqual((root / hello[-1]).read_bytes(), prior)
        finally:
            seed.write_bytes(original)

        if source_rebuild:
            # Retry with a broken current compiler. A cached driver must neither
            # mask this error nor lose its last working toolchain.
            (root / "compiler/main.zcr").write_bytes(b"fn broken(\n")
            failed = subprocess.run(install, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertNotEqual(failed.returncode, 0)
            expected_phase = (b"Building seed from Python seed" if historical else
                              b"Rebuilding and checking the native compiler and assembler")
            self.assertIn(expected_phase, failed.stdout)
            self.assertEqual(current.read_text().strip(), tag)
            self.assertEqual(build(), expected)
            self.assertEqual((root / hello[-1]).read_bytes(), prior)
        else:
            print("WINDOWS FAST INSTALL: source-rebuild recovery is layered in the cold job",
                  flush=True)
        current.write_text("../not-a-generation\n")
        rejected = subprocess.run([*cmd, *hello], cwd=root, env=env, capture_output=True)
        self.assertNotEqual(rejected.returncode, 0)
        self.assertIn(b"--install", rejected.stderr)


def fast_installed(prepared_pairs):
    """Exact-HEAD installed acceptance without repeating bootstrap --install.

    The pair was rebuilt and verified from a trusted main predecessor for this
    exact checkout by tools/anchor_artifact.py verify-current. Stage the same
    disposable source roots, build only the fresh JIT runner, publish the
    verified generation and run both real installed lanes plus non-rebuild
    recovery checks. Full from-source installation and failure recovery stay
    in the cold/layered job.
    """
    if sys.platform != "win32":
        raise RuntimeError("Windows fast installed acceptance requires native Windows")
    compiler_path, assembler_path = prepared_pairs
    compiler = compiler_path.read_bytes()
    assembler = assembler_path.read_bytes()
    if not compiler or not assembler:
        raise ValueError("empty verified Windows current pair")
    workers = runpy.run_path(str(ROOT / "tests/windows_install_workers.py"))
    parallel = os.environ.get("ZINCAR_WINDOWS_INSTALL_SERIAL") != "1"
    with workers["scratch"]() as core, workers["scratch"]() as native, \
            workers["scratch"]() as build:
        for path in (core, native, build):
            stage_install_checkout(path)
        started = perf_counter()
        jit_runner = BOOT["build_windows_jit"](build)
        print(f"WINDOWS FAST INSTALL built fresh JIT runner ({perf_counter()-started:.3f}s)",
              flush=True)
        core_cache = core / ".build/windows-x86_64"
        release = BOOT["publish_windows"](core_cache, compiler, assembler, jit_runner)
        tag = (core_cache / "current").read_text().strip()
        installed = tuple((release / name).read_bytes() for name in INSTALLED_TOOLS)
        if key(installed) != tag:
            raise ValueError("fast Windows publication hash mismatch")
        if any((core / "bin" / name).exists() for name in INSTALLED_TOOLS):
            raise ValueError("fast Windows publication leaked tools into source bin/")
        native_cache = native / ".build/windows-x86_64"
        copied = BOOT["publish_windows"](native_cache, *installed)
        if (copied.name != tag
                or tuple((copied / name).read_bytes() for name in INSTALLED_TOOLS) != installed):
            raise ValueError("fast Windows second root publication mismatch")
        workers["run_lanes"](Path(__file__).resolve(), {"core": core, "native": native},
                             parallel=parallel)
        started = perf_counter()
        Publication().verify_recovery(core, source_rebuild=False)
        print(f"WINDOWS FAST INSTALL recovery checks ({perf_counter()-started:.3f}s)", flush=True)
    # The fast path keeps the portable publication and handoff unit contracts.
    loader = unittest.TestLoader()
    suite = unittest.TestSuite()
    for case in (ToolHandoff, CorePaths, WorkerIsolation):
        suite.addTests(loader.loadTestsFromTestCase(case))
    suite.addTest(Publication("test_commit_and_recovery"))
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    if not result.wasSuccessful():
        raise SystemExit(1)
    print("WINDOWS FAST INSTALL PASS: verified exact-HEAD pair, installed CLI/publication/JIT/core",
          flush=True)


class WorkerIsolation(unittest.TestCase):
    def test_same_worker_lanes_in_serial_and_concurrent_modes(self):
        workers = runpy.run_path(str(ROOT / "tests/windows_install_workers.py"))

        class PortableJob:
            def __enter__(self):
                return self

            def assign(self, pid):
                if pid <= 0:
                    raise ValueError("worker PID is missing")

            def __exit__(self, *_):
                pass

        factory = workers["Job"] if sys.platform == "win32" else PortableJob
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp).resolve()
            script = root / "worker.py"
            script.write_text(
                "from pathlib import Path\nimport os, sys, time\n"
                "assert sys.stdin.buffer.readline(5) == b'RUN\\n'\n"
                "assert sys.argv[1] == '--installed-lane'\n"
                "role = sys.argv[2]; cwd = Path.cwd(); temp = Path(os.environ['TEMP'])\n"
                "assert cwd == Path(sys.argv[3]) and cwd.name == role\n"
                "assert temp.name == role and temp not in cwd.parents and cwd not in temp.parents\n"
                "assert os.environ['TMP'] == os.environ['TEMP']\n"
                "(cwd / 'passed').write_text(role)\n"
                "if cwd.parent.name == 'concurrent':\n"
                "    peer = cwd.parent / ('native' if role == 'core' else 'core') / 'passed'\n"
                "    for _ in range(100):\n"
                "        if peer.is_file(): break\n"
                "        time.sleep(.02)\n"
                "    else: raise RuntimeError('peer never ran concurrently')\n"
                "elif role == 'native':\n"
                "    assert (cwd.parent / 'core/passed').is_file()\n",
                encoding="utf-8")
            for parallel in (False, True):
                dst = root / ("concurrent" if parallel else "serial")
                roles = {role: dst / role for role in ("core", "native")}
                for path in roles.values():
                    path.mkdir(parents=True)
                spans, _ = workers["run_lanes"](script, roles, parallel=parallel, timeout=15,
                                                job_factory=factory)
                self.assertEqual(set(spans), set(roles))
                self.assertEqual([(p / "passed").read_text() for p in roles.values()], ["core", "native"])

    @unittest.skipUnless(sys.platform == "win32", "requires a native Windows Job Object")
    def test_lane_failure_kills_child_processes(self):
        workers = runpy.run_path(str(ROOT / "tests/windows_install_workers.py"))
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp).resolve()
            script = root / "failure.py"
            script.write_text(
                "from pathlib import Path\nimport subprocess, sys, time\n"
                "assert sys.stdin.buffer.readline(5) == b'RUN\\n'\n"
                "if sys.argv[2] == 'native': time.sleep(20); sys.exit(7)\n"
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                "Path('pid').write_text(str(p.pid))\n"
                "time.sleep(.25)\nsys.exit(6)\n", encoding="utf-8")
            roles = {role: root / role for role in ("core", "native")}
            for path in roles.values():
                path.mkdir()
            with self.assertRaisesRegex(ValueError, "core lane failed"):
                workers["run_lanes"](script, roles, timeout=10)
            pid = int((roles["core"] / "pid").read_text())
            found = subprocess.check_output(["tasklist", "/fi", f"PID eq {pid}", "/fo", "csv"])
            self.assertNotIn(f'"{pid}"'.encode("ascii"), found)


def installed_lane(args):
    if sys.platform != "win32":
        raise RuntimeError("installed Windows lane requires native Windows")
    if sys.stdin.buffer.readline(5) != b"RUN\n":
        raise RuntimeError("installed Windows lane did not receive its Job Object handshake")
    role, path = args
    Publication().verify_installed(Path(path), role)
    print(f"WINDOWS INSTALL PASS {role} native contract", flush=True)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--installed-lane"]:
        installed_lane(sys.argv[2:])
    elif sys.argv[1:2] == ["--prepared-pair"]:
        pair = Path(sys.argv[2]).resolve(strict=True)
        fast_installed((pair / "compiler.exe", pair / "assembler.exe"))
    else:
        unittest.main(verbosity=2)
