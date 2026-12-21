"""Fast unit checks for the developer report driver; no compiler setup."""
from pathlib import Path
import runpy
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

BENCH = runpy.run_path(str(Path(__file__).with_name("developer_baseline.py")))


class BaselineUnit(unittest.TestCase):
    def test_payload_metadata_matches_generated_bytes(self):
        data = bytes(range(256)) * 257
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "input"
            runner = BENCH["prepare_input"]

            def payload(argv, *, stdout=None, **kwargs):
                if len(argv) > 1 and argv[1] == "build":
                    self.assertEqual(argv[2:5], [Path("bench/developer_input.zcr"),
                                                 "--safe", "--module-source"])
                    self.assertEqual(argv[5], "lib/decimal.zcr")
                    return subprocess.CompletedProcess(argv, 0)
                self.assertEqual(argv[1:3], [str(len(data)), "10000000000000000"])
                stdout.write(data)
                return subprocess.CompletedProcess(argv, 0)

            with patch("subprocess.run", side_effect=payload):
                actual, expected = runner(path, len(data), -(2**64), Path(temp), timeout=5)
            self.assertEqual(actual["bytes"], len(data))
            self.assertEqual(actual["seed"], -(2**64))
            self.assertEqual(actual["sha256"], BENCH["digest"](data))
            self.assertEqual(expected, f'{actual["rolling_checksum"]:010d}\n'.encode())

            with patch("subprocess.run"):
                with self.assertRaisesRegex(RuntimeError, "wrote 0 bytes"):
                    runner(path, len(data), 0, Path(temp), timeout=5)

    @unittest.skipUnless(sys.platform in {"linux", "darwin"}, "uses POSIX process groups")
    def test_observes_first_byte_and_timeout(self):
        work = Path.cwd()
        observed = BENCH["observed_output"]
        first, total, output = observed(
            [sys.executable, "-c", "import os; os.write(1,b'zincar-ready\\n')"], work, timeout=5)
        self.assertEqual(output, b"zincar-ready\n")
        self.assertGreater(first, 0)
        self.assertGreaterEqual(total, first)
        with self.assertRaisesRegex(RuntimeError, "timed out"):
            observed([sys.executable, "-c", "import time; time.sleep(50)"], work, timeout=1)
        with self.assertRaisesRegex(RuntimeError, "failed"):
            observed([sys.executable, "-c", "print('bad',file=__import__('sys').stderr)"],
                     work, timeout=5)


if __name__ == "__main__":
    unittest.main()
