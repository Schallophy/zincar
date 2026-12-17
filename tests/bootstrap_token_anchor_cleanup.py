"""Focused tests for bounded cleanup of already-exited Win64 witnesses."""
from pathlib import Path
import runpy
import unittest
from unittest.mock import Mock, patch


class Cleanup(unittest.TestCase):
    @staticmethod
    def denied(code):
        exc = PermissionError("test deletion denied")
        exc.winerror = code
        return exc

    def setUp(self):
        self.unlink = runpy.run_path(str(Path(__file__).with_name(
            "bootstrap_token_anchor.py")))["unlink_exited_windows_probe"]
        self.sleep = Mock()
        patcher = patch.dict(self.unlink.__globals__, sleep=self.sleep)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = Mock()

    def test_short_delay_then_success(self):
        self.path.unlink.side_effect = [self.denied(5), self.denied(32), None]
        self.unlink(self.path)
        self.assertEqual(self.path.unlink.call_count, 3)
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [0.02, 0.05])

    def test_persistent_access_denied_still_fails(self):
        error = self.denied(5)
        self.path.unlink.side_effect = error
        with self.assertRaises(PermissionError) as caught:
            self.unlink(self.path)
        self.assertIs(caught.exception, error)
        self.assertEqual(self.path.unlink.call_count, 8)
        self.assertLess(sum(call.args[0] for call in self.sleep.call_args_list), 3.0)

    def test_other_errors_not_retried(self):
        for error in (self.denied(1314), FileNotFoundError("unexpected missing witness")):
            self.path.reset_mock()
            self.path.unlink.side_effect = error
            with self.subTest(error=error), self.assertRaises(type(error)):
                self.unlink(self.path)
            self.path.unlink.assert_called_once_with()
        self.sleep.assert_not_called()


if __name__ == "__main__":
    unittest.main()
