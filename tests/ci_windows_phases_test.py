"""Check actual independent child processes and the Windows Job kill boundary."""
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
import json
import os
import runpy
import tempfile
from time import sleep
import unittest

PHASES = runpy.run_path(str(Path(__file__).with_name("ci_windows_phases.py")))


class RecordJob:
    def __enter__(self):
        self.pids = []
        return self

    def assign(self, pid):
        self.pids.append(pid)

    def __exit__(self, *_):
        for pid in self.pids:
            try:
                os.kill(pid, 9)
            except ProcessLookupError:
                pass


PHASE_CODE = """import json, os, sys, time
from pathlib import Path
phase, target = sys.argv[1:]
assert target == 'windows-x86_64'
assert os.environ['BOOTSTRAP_DIR'] == os.environ['PY'] == ''
t = Path(os.environ['TEMP'])
assert t == Path(os.environ['TMP']) == Path(os.environ['TMPDIR'])
assert list(t.iterdir()) == []
assert Path.cwd().name == phase
assert not Path('.build').exists()
start = time.monotonic()
time.sleep(SLEEP)
ending = time.monotonic()
Path('envelope.json').write_text(json.dumps([phase, str(t), start, ending]))
print('fixture phase', phase)
sys.exit(EXIT)
"""


class TestPhases(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(prefix="Windows phase ! ")
        self.addCleanup(self.tmp.cleanup)
        self.tmpdir = Path(self.tmp.name)
        self.roots = {role: self.tmpdir / role for role in ("cold", "installed")}
        self.output = StringIO()
        self.job = PHASES["WORKERS"]["Job"] if os.name == "nt" else RecordJob
        for root in self.roots.values():
            (root / "tests").mkdir(parents=True)

    def write(self, code, role):
        (self.roots[role] / "tests/ci_source_install.py").write_text(code, encoding="utf-8")

    def invoke(self, parallel, **kw):
        with redirect_stdout(self.output):
            return PHASES["exercise"](self.roots, parallel=parallel, job_factory=self.job, **kw)

    def compare(self, parallel):
        # Use an explicit cross-process handshake: macOS Python 3.9
        # monotonic timestamps are only comparable within one process.
        sync = """
cold_done = t.parent / 'cold-done'
installed_started = t.parent / 'installed-started'
if phase == 'installed':
    assert cold_done.exists() != PARALLEL
    installed_started.touch()
elif PARALLEL:
    deadline = time.monotonic() + 5
    while not installed_started.exists() and time.monotonic() < deadline:
        time.sleep(.01)
    assert installed_started.exists(), 'installed phase did not overlap cold'
"""
        for role in self.roots:
            code = PHASE_CODE.replace("start = time.monotonic()", sync.replace("PARALLEL", repr(parallel)) +
                                      "\nstart = time.monotonic()")
            code = code.replace("ending = time.monotonic()",
                                "ending = time.monotonic()\nif phase == 'cold': cold_done.touch()")
            self.write(code.replace("SLEEP", "0.6").replace("EXIT", "0"), role)
        self.invoke(parallel)
        records = [json.loads((root / "envelope.json").read_text()) for root in self.roots.values()]
        self.assertEqual([r[0] for r in records], ["cold", "installed"])
        self.assertNotEqual(records[0][1], records[1][1])
        self.assertTrue(all(r[3] >= r[2] for r in records))
        self.assertFalse(any(Path(r[1]).exists() for r in records))
        self.assertIn("fixture phase cold", self.output.getvalue())
        self.assertIn("fixture phase installed", self.output.getvalue())
        self.assertIn("WINDOWS PHASES PASS", self.output.getvalue())

    def test_serial_same_contract(self):
        self.compare(False)

    def test_parallel_isolated_and_overlap(self):
        self.compare(True)

    def test_serial_failure_not_green_or_installed(self):
        self.write(PHASE_CODE.replace("SLEEP", "0").replace("EXIT", "23"), "cold")
        self.write("raise AssertionError('started incorrectly')", "installed")
        with self.assertRaisesRegex(RuntimeError, "cold phase exited 23"):
            self.invoke(False)
        self.assertNotIn("installed phase", self.output.getvalue())
        self.assertNotIn("WINDOWS PHASES PASS", self.output.getvalue())

    def test_timeout_not_green(self):
        for role in self.roots:
            self.write("import time; time.sleep(60)", role)
        with self.assertRaises(TimeoutError):
            self.invoke(True, timeout=.8)
        self.assertNotIn("WINDOWS PHASES PASS", self.output.getvalue())

    def test_alias_and_warm_checkout_rejected(self):
        self.roots["cold"] = self.roots["installed"]
        with self.assertRaisesRegex(ValueError, "disjoint"):
            self.invoke(True)
        self.roots["cold"] = self.tmpdir / "cold"
        (self.roots["installed"] / ".build").mkdir()
        with self.assertRaisesRegex(ValueError, "checkout-local"):
            self.invoke(True)

    @unittest.skipUnless(os.name == "nt", "proves native Windows Job Object cleanup")
    def test_failure_kills_child_and_grandchild(self):
        ready = self.tmpdir / "child-ready"
        leaked = self.tmpdir / "child-survived"
        child = ("import time; from pathlib import Path; "
                 f"Path({str(ready)!r}).touch(); time.sleep(2); Path({str(leaked)!r}).touch()")
        self.write("import subprocess, sys, time\n"
                   f"subprocess.Popen([sys.executable, '-I', '-B', '-c', {child!r}])\n"
                   "time.sleep(120)\n", "installed")
        self.write(f"""import time
from pathlib import Path
for _ in range(250):
    if Path({str(ready)!r}).exists():
        raise SystemExit(23)
    time.sleep(.02)
raise SystemExit(24)
""", "cold")
        with self.assertRaisesRegex(RuntimeError, "cold phase exited 23"):
            self.invoke(True)
        self.assertTrue(ready.is_file())
        sleep(2.1)
        self.assertFalse(leaked.exists())


if __name__ == "__main__":
    unittest.main(verbosity=2)
