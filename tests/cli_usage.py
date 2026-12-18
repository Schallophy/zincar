"""Test the public command-line entry point without an installed toolchain."""
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"


class Usage(unittest.TestCase):
    def invoke(self, *args):
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            if WINDOWS:
                driver = directory / "zincar.cmd"
                driver.write_bytes((ROOT / "bin" / driver.name).read_bytes())
                prefix = [str(Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"),
                          "/d", "/v:off", "/c", driver.name]
            else:
                prefix = [str(ROOT / "bin" / "zincar")]
            result = subprocess.run([*prefix, *args], cwd=directory,
                                    capture_output=True, timeout=10)
            self.assertFalse((directory / ".build").exists())
            return result

    def test_explicit_help(self):
        commands = ("build", "stack-report") if WINDOWS else (
            "build", "run", "check", "stack-report", "emit-elf-asm",
            "emit-macho-asm", "emit-coff-asm", "emit-c-abi", "test", "rebootstrap")
        for cmd in ((), *((verb,) for verb in commands)):
            for flag in ("--help", "-h"):
                with self.subTest(command=cmd, flag=flag):
                    result = self.invoke(*cmd, flag)
                    self.assertEqual(result.returncode, 0, result.stderr)
                    self.assertTrue(result.stdout.lower().startswith(b"usage:"))
                    self.assertEqual(result.stderr, b"")

    def test_errors(self):
        for args in ((), ("build",), ("--unknown",), ("--help", "extra"),
                     ("build", "--help", "extra")):
            with self.subTest(args=args):
                result = self.invoke(*args)
                self.assertEqual(result.returncode, 2, result.stderr)
                self.assertEqual(result.stdout, b"")
                self.assertTrue(result.stderr.lower().startswith(b"usage:"))

    def test_safety_modes_cannot_be_combined(self):
        commands = ("build", "stack-report", "emit-c-abi") if WINDOWS else (
            "", "build", "check", "run", "stack-report", "emit-c-abi")
        for command in commands:
            prefix = (command,) if command else ()
            for flags in (("--safe", "--raw"), ("--raw", "--safe")):
                with self.subTest(command=command, flags=flags):
                    result = self.invoke(*prefix, "missing.zcr", *flags)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertEqual(result.stdout, b"")
                    self.assertIn(b"--safe and --raw are mutually exclusive", result.stderr)

    @unittest.skipUnless(WINDOWS, "requires native cmd.exe quoting")
    def test_help_rejects_explicit_empty_trailing_argument(self):
        for command in ((), ("build",), ("stack-report",)):
            for tail in (("",), ("", "extra"), ("", "", "extra")):
                with self.subTest(command=command, tail=tail):
                    result = self.invoke(*command, "--help", *tail)
                    self.assertEqual(result.returncode, 2, result.stderr)
                    self.assertEqual(result.stdout, b"")
                    self.assertTrue(result.stderr.lower().startswith(b"usage:"))


if __name__ == "__main__":
    unittest.main()
