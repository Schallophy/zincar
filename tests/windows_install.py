"""Windows installation contract. Run: python -I -B tests/windows_install.py.

All writes go to disposable directories. Publication fault tests also run
on POSIX; actual cmd.exe and compiler execution require native Windows x64.
"""
import hashlib
import os
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
BOOT = runpy.run_path(str(ROOT / "tools/bootstrap.py"))
TOOLS = ("zincar1.exe", "zincar-as.exe")


def key(pair):
    return hashlib.sha256(b"".join(hashlib.sha256(data).digest() for data in pair)).hexdigest()


class ToolHandoff(unittest.TestCase):
    def test_wrapped_then_native(self):
        # Exercise the staged handoff even on POSIX. Only record commands;
        # the Windows checkout test below still runs the actual toolchain.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            BOOT["stage_sources"](root, windows=True)
            stage = runpy.run_path(str(root / "tools/windows_cold.py"))["native_stage"]
            target = "--target=windows-x86_64"
            with mock.patch("subprocess.run", return_value=subprocess.CompletedProcess([], 0)) as run, \
                    mock.patch("builtins.print"):
                wrapped = ("prev.exe", "old-as.exe")
                first = stage("first", root, "compiler/", wrapped, True)
                self.assertEqual([c.args[0] for c in run.call_args_list], [
                    [wrapped[0], "compiler/as.zcr", target],
                    [wrapped[1], "native-stage.cas", target],
                    [wrapped[0], "compiler/main.zcr", target],
                    [first[1], "native-stage.cas", target],
                ])
                run.reset_mock()
                stage("next", root, "compiler/", first, False)
                self.assertEqual([c.args[0] for c in run.call_args_list if c.args[0][0] == first[0]],
                                 [[first[0], src, target, "--stack=compiler"] for src in
                                  ("examples/hello.zcr", "compiler/as.zcr", "compiler/main.zcr")])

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
        with tempfile.TemporaryDirectory(prefix="Zincar install ! ") as tmp:
            root = Path(tmp)
            BOOT["stage_sources"](root, windows=True)
            cache = root / ".build/windows-x86_64"
            current = cache / "current"
            install = [sys.executable, "-I", "-B", "tools/bootstrap.py", "--install"]
            system32 = Path(os.environ["SystemRoot"]) / "System32"
            cmd = [system32 / "cmd.exe", "/d", "/v:off", "/c", r"bin\zincar.cmd", "build"]
            env = dict(os.environ, PATH=str(system32))
            hello = ["examples/hello.zcr", "-o", "installed hello.exe"]

            def build():
                subprocess.run([*cmd, *hello], cwd=root, env=env, check=True)
                return subprocess.check_output([root / hello[-1]], cwd=root, env=env)

            self.assertFalse(current.exists())
            subprocess.run(install, cwd=root, check=True)
            tag = current.read_text().strip()
            pair = tuple((cache / tag / name).read_bytes() for name in TOOLS)
            self.assertEqual(key(pair), tag)
            self.assertFalse(any((root / "bin" / name).exists() for name in TOOLS))
            expected = b'hello, zincar\n1 + 1 = 2\nzcr_strlen("abcd") = 4\n'
            self.assertEqual(build(), expected)
            path = root / hello[-1]
            published = path.read_bytes()
            self.assertFalse([p for p in root.glob(path.name + ".*") if p.suffix != ".zincar-cache"])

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
            self.assertEqual(image.stat().st_mtime_ns, initial)
            leaf_time = leaf.stat()
            leaf.write_bytes(leaf.read_bytes().replace(b"42", b"44"))
            os.utime(leaf, ns=(leaf_time.st_atime_ns, leaf_time.st_mtime_ns))
            self.assertEqual(leaf.stat().st_mtime_ns, leaf_time.st_mtime_ns)
            cached_build(False, 44)
            cached_build(True, 44)
            cached_build(False, 44, "--safe")
            cached_build(True, 44, "--safe")
            stamp.write_bytes(b"incomplete")
            cached_build(False, 44, "--safe")
            image.write_bytes(published)
            cached_build(False, 44, "--safe")
            cached_build(True, 44, "--safe")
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
            subprocess.run([*cmd, (example / "zjq.zcr").as_posix(), "-o", exe.name],
                           cwd=root, env=env, check=True)
            smoke = runpy.run_path(str(ROOT / "tests/zjq_smoke.py"))
            smoke["exercise"](exe, root, root, "Windows source installation", env=env)
            lint = root / "installed zjsonlint.exe"
            smoke["assert_checked_build"](cmd, root, root, "Windows source installation", env=env)
            smoke["checked_build"](cmd, (example / "zjsonlint.zcr").as_posix(), lint.name, root,
                                   env=env)
            smoke["exercise_lint"](lint, root, root, "Windows source installation", env=env)

            # Run the shared generic fixture with the installed Windows pair.
            # The checked executable must handle both signed and unsigned
            # specializations, reusing a generic call inside another template.
            generic_src = "generics-first.zcr"
            shutil.copyfile(ROOT / "tests/fixtures" / generic_src, root / generic_src)
            generic = root / "installed generics.exe"
            smoke["checked_build"](cmd, generic_src, generic.name, root, env=env)
            ran = subprocess.run([generic], cwd=root, env=env, capture_output=True, timeout=15)
            self.assertEqual((ran.returncode, ran.stdout, ran.stderr), (42, b"", b""))
            print("PASS: Windows source installation: checked generic functions exit 42")

            enum_src = "generic-enums.zcr"
            shutil.copyfile(ROOT / "tests/fixtures" / enum_src, root / enum_src)
            enum_exe = root / "installed generic enums.exe"
            smoke["checked_build"](cmd, enum_src, enum_exe.name, root, env=env)
            ran = subprocess.run([enum_exe], cwd=root, env=env, capture_output=True, timeout=15)
            self.assertEqual((ran.returncode, ran.stdout, ran.stderr), (42, b"", b""))
            print("PASS: Windows source installation: checked generic enums exit 42")

            for record_src in ("record-local.zcr", "record-fn.zcr", "record-nested.zcr"):
                shutil.copyfile(ROOT / "tests/fixtures" / record_src, root / record_src)
                record_exe = root / ("installed " + Path(record_src).stem + ".exe")
                smoke["checked_build"](cmd, record_src, record_exe.name, root, env=env)
                ran = subprocess.run([record_exe], cwd=root, env=env, capture_output=True, timeout=15)
                self.assertEqual(ran.returncode, 42, (record_src, ran.stderr))
                print(f"PASS: Windows source installation: {record_src} exit 42")

            # The installed cmd resolves logical imports from its kit,
            # even when the project path has spaces and an exclamation mark.
            std_src = root / "logical ! standard.zcr"
            std_src.write_text(
                'import "std:option";\nimport "std:result";\n'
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

            io_src = "stdio-first.zcr"
            shutil.copyfile(ROOT / "tests/fixtures" / io_src, root / io_src)
            io_out = root / "installed std io.exe"
            smoke["checked_build"](cmd, io_src, io_out.name, root, env=env)
            for data in (b"", b"input", b"a\x00b"):
                io = subprocess.run([io_out], cwd=root, env=env, input=data, capture_output=True, timeout=15)
                self.assertEqual((io.returncode, io.stdout, io.stderr), (0, data + b"|ok\n", b"note\n"))
            print("PASS: Windows source installation: checked std:io with native streams")


            # Reuse the freshly installed compiler, including its logical std
            # root and checked normal- and error-path file cleanup.
            prop_src = Path("tests/fixtures/propagation-first.zcr")
            (root / prop_src).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / prop_src, root / prop_src)
            prop_exe = root / "installed propagation.exe"
            smoke["checked_build"](cmd, prop_src.as_posix(), prop_exe.name, root, env=env)
            file = root / "prop ! input"
            empty = root / "prop empty"
            file.write_bytes(b"x")
            empty.write_bytes(b"")
            ran = subprocess.run([prop_exe, file, empty, root / "prop missing"],
                                 cwd=root, env=env, capture_output=True, timeout=15)
            self.assertEqual((ran.returncode, ran.stdout, ran.stderr), (42, b"", b""))
            print("PASS: Windows source installation: checked propagation cleanup exit 42")

            # Exercise the same checked directory search as POSIX, using only
            # the toolchain independently installed in the test checkout.
            scan_src = example / "zscan.zcr"
            shutil.copyfile(ROOT / scan_src, root / scan_src)
            scan = root / "installed zscan.exe"
            smoke["checked_build"](cmd, scan_src.as_posix(), scan.name, root, env=env)
            scan_smoke = runpy.run_path(str(ROOT / "tests/zscan_smoke.py"))
            scan_smoke["exercise"](scan, root, root, "Windows source installation", env=env)

            # Both examples/zcat.zcr and its library inputs are already in
            # stage_sources; use the installed pair, not a second bootstrap.
            cat = root / "installed zcat.exe"
            smoke["checked_build"](cmd, "examples/zcat.zcr", cat.name, root, env=env)
            cat_smoke = runpy.run_path(str(ROOT / "tests/zcat_smoke.py"))
            cat_work = root / "zcat smoke"
            cat_work.mkdir()
            cat_smoke["exercise"](cat, cat_work, env=env)

            if os.environ.get("ZINCAR_TEST_COFF") == "1":
                coff = runpy.run_path(str(ROOT / "tests/coff_asm_compat.py"))
                coff["verify"](root, cache / tag / TOOLS[0], cache / tag / TOOLS[1])
                hosted = runpy.run_path(str(ROOT / "tests/c_abi_windows.py"))
                hosted["verify"](root, ROOT / "tests/fixtures/c-abi",
                                 [*cmd[:-1], "emit-c-abi"], env)

            # Reproducibility gate: a benign seed edit fails before any build.
            seed = root / "seed/main.zcr"
            original = seed.read_bytes()
            seed.write_bytes(original + b"\n")
            rejected = subprocess.run(install, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn(b"bootstrap seed pin mismatch: seed/main.zcr", rejected.stdout)
            self.assertNotIn(b"Building seed from Python seed", rejected.stdout)
            self.assertEqual(current.read_text().strip(), tag)
            seed.write_bytes(original)

            # Retry with a broken current compiler. A cached driver must neither
            # mask this error nor lose its last working toolchain.
            (root / "compiler/main.zcr").write_bytes(b"fn broken(\n")
            failed = subprocess.run(install, cwd=root, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            self.assertNotEqual(failed.returncode, 0)
            self.assertIn(b"Building seed from Python seed", failed.stdout)
            self.assertEqual(current.read_text().strip(), tag)
            self.assertEqual(build(), expected)
            current.write_text("../not-a-generation\n")
            rejected = subprocess.run([*cmd, *hello], cwd=root, env=env, capture_output=True)
            self.assertNotEqual(rejected.returncode, 0)
            self.assertIn(b"--install", rejected.stderr)


if __name__ == "__main__":
    unittest.main(verbosity=2)
