"""Fast unit checks for the developer report driver; no compiler setup."""
from pathlib import Path
import runpy
import sys
import tempfile
import unittest

BENCH = runpy.run_path(str(Path(__file__).with_name("developer_baseline.py")))


class BaselineUnit(unittest.TestCase):
    def test_inputs_keep_exact_recipe_and_digest(self):
        with tempfile.TemporaryDirectory() as temp:
            path = Path(temp) / "input"
            first, expected = BENCH["prepare_input"](path, 65537, 7)
            before = path.read_bytes()
            second, repeated = BENCH["prepare_input"](path, 65537, 7)
            self.assertEqual((first, expected, before), (second, repeated, path.read_bytes()))
            self.assertEqual(first["sha256"], BENCH["digest"](before))
            self.assertEqual(expected, f'{first["rolling_checksum"]:010d}\n'.encode())
            self.assertNotEqual(first["sha256"], BENCH["prepare_input"](path, 65537, 8)[0]["sha256"])
            empty, expected = BENCH["prepare_input"](path, 0, 7)
            self.assertEqual(empty["sha256"], BENCH["digest"](b""))
            self.assertEqual(expected, b"0000000000\n")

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
