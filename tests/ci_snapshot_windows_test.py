"""Portable controller/receipt fixtures and native Windows Job Object witness."""
import contextlib
import io
import os
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
WORKERS = runpy.run_path(str(ROOT / "tests/ci_snapshot_windows_workers.py"))
NATIVE = runpy.run_path(str(ROOT / "tests/ci_main_snapshot_native.py"))


class PortableJob:
    def __enter__(self):
        return self

    def assign(self, pid):
        if pid <= 0:
            raise ValueError("unexpected worker PID")

    def __exit__(self, *_):
        pass


class Protocol(unittest.TestCase):
    def test_receipt_role_and_runner_digest(self):
        merge = "0" * 40
        pair = dict(compiler=b"compiler", assembler=b"assembler", runner=b"runner")
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            receipt = NATIVE["audit_receipt"](Path(tmp), "windows-x86_64", merge, pair,
                                              windows_contract=True)
            with self.assertRaises(ValueError):
                NATIVE["verified_receipt"](receipt, "windows-x86_64", merge)
            self.assertEqual(NATIVE["verified_receipt"](receipt, "windows-x86_64", merge,
                                                       windows_contract=True), pair)
            (receipt / "runner").write_bytes(b"different runner")
            with self.assertRaises(ValueError):
                NATIVE["verified_receipt"](receipt, "windows-x86_64", merge, windows_contract=True)

    def test_comparison_scratch_is_short_canonical_and_distinct(self):
        with tempfile.TemporaryDirectory() as tmp:
            runner = Path(tmp).resolve(strict=True)
            with mock.patch.dict(os.environ, {"RUNNER_TEMP": str(runner)}):
                with WORKERS["scratch_arm"]() as first, WORKERS["scratch_arm"]() as second:
                    self.assertNotEqual(first, second)
                    self.assertEqual(first.parent.parent, runner)
                    self.assertEqual(second.parent.parent, runner)
                    self.assertLessEqual(len(first.relative_to(runner).as_posix()), 12)
                    first.mkdir()
                    second.mkdir()
                self.assertFalse(first.parent.exists())
                self.assertFalse(second.parent.exists())

    def test_same_roles_with_isolated_environment_and_order(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp).resolve()
            script = root / "worker.py"
            script.write_text(
                "from pathlib import Path\nimport os, sys, time\n"
                "assert sys.stdin.buffer.readline(5) == b'RUN\\n'\n"
                "assert sys.argv[1] == '--windows-lane'\n"
                "role = sys.argv[2]; cwd = Path.cwd(); home = Path(os.environ['TEMP'])\n"
                "assert cwd.name == role and home.parent == cwd\n"
                "assert os.environ['TMP'] == os.environ['TEMP']\n"
                "(home / 'passed').write_text(role)\n"
                "if cwd.parent.name == 'concurrent':\n"
                "    peer = cwd.parent / ('native' if role == 'core' else 'core') / 't/passed'\n"
                "    for attempt in range(100):\n"
                "        if peer.is_file(): break\n"
                "        time.sleep(.02)\n"
                "    else: raise RuntimeError('peer never ran concurrently')\n"
                "elif role == 'native':\n"
                "    assert (cwd.parent / 'core/t/passed').is_file()\n",
                encoding="utf-8")
            factory = WORKERS["Job"] if sys.platform == "win32" else PortableJob
            for parallel in (False, True):
                dst = root / ("concurrent" if parallel else "serial")
                spans, elapsed = WORKERS["run_lanes"](script, root, dst, root, "0" * 40,
                                                      parallel, timeout=15, job_factory=factory)
                self.assertEqual(set(spans), {"core", "native"})
                self.assertTrue(all(status == 0 for status, _ in spans.values()))
                self.assertGreater(elapsed, 0)

    @unittest.skipUnless(sys.platform == "win32", "requires native Windows Job Object")
    def test_failure_terminates_descendants(self):
        with tempfile.TemporaryDirectory() as tmp, contextlib.redirect_stdout(io.StringIO()):
            root = Path(tmp).resolve()
            script = root / "worker.py"
            script.write_text(
                "from pathlib import Path\nimport subprocess, sys, time\n"
                "assert sys.stdin.buffer.readline(5) == b'RUN\\n'\n"
                "if sys.argv[2] == 'native': time.sleep(20); sys.exit(77)\n"
                "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
                "Path('pid').write_text(str(p.pid))\n"
                "time.sleep(.25)\nsys.exit(6)\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "core failed"):
                WORKERS["run_lanes"](script, root, root / "failure", root, "0" * 40, True, timeout=10)
            pid = int((root / "failure/core/pid").read_text())
            found = subprocess.check_output(["tasklist", "/fi", f"PID eq {pid}", "/fo", "csv"])
            self.assertNotIn(f'"{pid}"'.encode("ascii"), found)


if __name__ == "__main__":
    unittest.main(verbosity=2)
