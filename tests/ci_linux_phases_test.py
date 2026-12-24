"""Exercise the Linux pilot supervisor without building Zincar."""
import os
from pathlib import Path
import runpy
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
HARNESS = runpy.run_path(str(ROOT / "tests/ci_linux_phases.py"))
SUPERVISE = HARNESS["supervise"]


@unittest.skipUnless(sys.platform == "linux", "Linux process groups only")
class PhaseHarnessTest(unittest.TestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = Path(td.name)

    def command(self, name, program):
        return [sys.executable, "-I", "-B", "-c", program], self.root, os.environ.copy(), self.root / name

    def assert_stopped(self, pid):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            proc = Path(f"/proc/{pid}/stat")
            try:
                if proc.read_text().rsplit(")", 1)[1].split()[0] == "Z":
                    return
            except (FileNotFoundError, ProcessLookupError):
                return
            time.sleep(0.02)
        self.fail(f"process {pid} survived group cleanup")

    def child(self, rest):
        return (
            "from pathlib import Path\nimport subprocess, sys, time\n"
            "proc = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(60)'])\n"
            "Path('child.tmp').write_text(str(proc.pid))\nPath('child.tmp').replace('child')\n" + rest
        )

    def test_procfs_disappearing_during_read_is_an_exit(self):
        # Linux can return ESRCH from an open stat file after reaping.
        with mock.patch.object(Path, "read_text", side_effect=ProcessLookupError):
            self.assert_stopped(1234)

    def test_parallel_failure_terminates_peer_and_its_descendant(self):
        commands = {
            "peer": self.command("peer", self.child("print('peer started', flush=True)\ntime.sleep(60)")),
            "failure": self.command("failure",
                "from pathlib import Path\nimport time\n"
                "while not Path('child').exists(): time.sleep(.01)\n"
                "print('actual failure', flush=True)\nraise SystemExit(23)"),
        }
        with self.assertRaisesRegex(RuntimeError, r"failure failed \(exit 23\)"):
            SUPERVISE(commands, parallel=True, timeout=5)
        self.assert_stopped(int((self.root / "child").read_text()))
        self.assertIn("actual failure", (self.root / "failure").read_text())

    def test_deadline_kills_grandchildren(self):
        commands = {"hung": self.command("hung", self.child("time.sleep(60)"))}
        with self.assertRaisesRegex(TimeoutError, "hung exceeded its lane deadline"):
            SUPERVISE(commands, parallel=True, timeout=5, lane_timeouts={"hung": 1})
        self.assert_stopped(int((self.root / "child").read_text()))

    def test_serial_failure_does_not_run_next_lane(self):
        commands = {
            "early": self.command("early", "raise SystemExit(7)"),
            "not-run": self.command("not-run", "raise AssertionError('must not run')"),
        }
        with self.assertRaisesRegex(RuntimeError, r"early failed \(exit 7\)"):
            SUPERVISE(commands, parallel=False, timeout=5)
        self.assertFalse((self.root / "not-run").exists())

    def test_success_does_not_leave_background_child(self):
        commands = {"leader": self.command("leader", self.child("print('done')"))}
        self.assertGreater(SUPERVISE(commands, parallel=False, timeout=5), 0)
        self.assert_stopped(int((self.root / "child").read_text()))

    def test_python_environment_does_not_inherit_another_lane_path(self):
        python = Path(sys.executable).resolve()
        env = HARNESS["python_env"](python, "a" * 40)
        self.assertEqual(env["PY"], str(python))
        self.assertEqual(env["PATH"].split(os.pathsep)[0], str(python.parent))
        self.assertEqual(env["GITHUB_SHA"], "a" * 40)
        self.assertNotIn("PYTHONPATH", env)
        self.assertNotIn("BOOTSTRAP_DIR", env)


class PairComparisonTest(unittest.TestCase):
    def test_requires_both_identical_nonempty_regular_tools(self):
        with tempfile.TemporaryDirectory() as td:
            historical, native = Path(td) / "historical", Path(td) / "native"
            historical.mkdir()
            native.mkdir()
            compare = HARNESS["compare_pairs"]
            (historical / "compiler").write_bytes(b"compiler")
            (native / "zincar1").write_bytes(b"compiler")
            with self.assertRaisesRegex(ValueError, "missing regular cold comparison tool: assembler"):
                compare(historical, native)
            (historical / "assembler").write_bytes(b"assembler")
            (native / "zincar-as").write_bytes(b"assembler")
            compare(historical, native)
            (native / "zincar-as").write_bytes(b"different")
            with self.assertRaisesRegex(ValueError, "historical/native cold assembler mismatch"):
                compare(historical, native)
            (historical / "compiler").write_bytes(b"")
            (native / "zincar1").write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "historical/native cold compiler mismatch"):
                compare(historical, native)


class PosixCheckoutTest(unittest.TestCase):
    def test_parallel_native_acceptance_requires_distinct_roots(self):
        check = runpy.run_path(str(ROOT / "tests/ci_source_install.py"))["independent_roots"]
        with tempfile.TemporaryDirectory() as td:
            first, second, third = (Path(td) / name for name in ("cold", "installed", "strict"))
            for root in (first, second, third):
                root.mkdir()
            self.assertEqual(check([first, second, third]), [p.resolve() for p in (first, second, third)])
            nested = first / "nested"
            nested.mkdir()
            alias = Path(td) / "alias"
            alias.symlink_to(first, target_is_directory=True)
            for other in (first, nested, alias):
                with self.subTest(other=other):
                    with self.assertRaisesRegex(ValueError, "separate checkouts"):
                        check([first, other, third])


if __name__ == "__main__":
    unittest.main()
