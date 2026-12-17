"""Verify narrowly scoped, bounded teardown and preserved test failures."""
from contextlib import redirect_stderr
import io
import os
from pathlib import Path
import runpy
import stat
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[1]
TOOLS = runpy.run_path(str(ROOT / "tools/bootstrap_scratch.py"))


def denied(code):
    exc = PermissionError("test deletion denied")
    exc.winerror = code
    return exc


class Cleanup(unittest.TestCase):
    def setUp(self):
        self.callback = TOOLS["cleanup_windows_arm64_scratch"]
        self.sleep = Mock()
        patcher = patch.dict(self.callback.__globals__, sleep=self.sleep)
        patcher.start()
        self.addCleanup(patcher.stop)
        scratch = tempfile.TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.dir = Path(scratch.name)
        self.exe = self.dir / "witness.exe"
        self.exe.write_bytes(b"scratch")

    def simulate(self, failure, *, path=None, operation=os.unlink, sequence=(), entry=None):
        path = path or self.exe
        def failing_rmtree(root, *, onerror):
            self.assertEqual(root, self.dir)
            onerror(operation, path, (type(failure), failure, None))
        with patch("shutil.rmtree", side_effect=failing_rmtree), patch.object(
                Path, "unlink", side_effect=sequence) as retry:
            self.retry = retry
            if entry is None:
                self.callback(self.dir)
            else:
                with patch.object(Path, "lstat", return_value=entry):
                    self.callback(self.dir)

    def test_short_delay_then_success(self):
        self.simulate(denied(5), sequence=[denied(32), None])
        self.assertEqual(self.retry.call_count, 2)
        self.assertEqual([call.args[0] for call in self.sleep.call_args_list], [0.02, 0.05])

    def test_persistent_denial_fails(self):
        error = denied(5)
        with self.assertRaises(PermissionError) as caught:
            self.simulate(error, sequence=[error] * 7)
        self.assertIs(caught.exception, error)
        self.assertEqual(self.retry.call_count, 7)
        self.assertLess(sum(call.args[0] for call in self.sleep.call_args_list), 3.0)

    def test_multiple_executables_share_one_budget(self):
        second = self.dir / "second.exe"
        second.write_bytes(b"scratch")
        error = denied(5)

        def failing_rmtree(root, *, onerror):
            for path in (self.exe, second):
                onerror(os.unlink, path, (type(error), error, None))

        with patch("shutil.rmtree", side_effect=failing_rmtree), patch.object(
                Path, "unlink") as retry, patch.dict(self.callback.__globals__, {
                    "monotonic": Mock(side_effect=[10.0, 10.0, 12.99]),
                }):
            with self.assertRaises(PermissionError) as caught:
                self.callback(self.dir)
            self.assertIs(caught.exception, error)
            retry.assert_called_once_with()
        self.sleep.assert_called_once_with(0.02)

    def test_other_errors_or_non_generated_file_not_retried(self):
        for error, path, operation in (
                (denied(1314), self.exe, os.unlink),
                (FileNotFoundError("unexpected missing witness"), self.exe, os.unlink),
                (denied(5), self.dir / "assembly.s", os.unlink),
                (denied(5), self.exe, os.rmdir)):
            with self.subTest(error=error, path=path, operation=operation):
                with self.assertRaises(type(error)) as caught:
                    self.simulate(error, path=path, operation=operation)
                self.assertIs(caught.exception, error)
                self.retry.assert_not_called()
        self.sleep.assert_not_called()

    def test_never_retry_reparse_point(self):
        error = denied(5)
        with self.assertRaises(PermissionError) as caught:
            self.simulate(error, entry=SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=1024))
        self.assertIs(caught.exception, error)
        self.retry.assert_not_called()

    def test_second_cleanup_error_cannot_replace_primary_failure(self):
        scratch = TOOLS["bootstrap_scratch"].__wrapped__
        cleanup_error, test_error = denied(5), ValueError("validation failed first")
        with patch.dict(scratch.__globals__, {
                "windows_arm64_python": lambda: True,
                "cleanup_windows_arm64_scratch": Mock(side_effect=cleanup_error),
        }), redirect_stderr(io.StringIO()) as log:
            with self.assertRaises(ValueError) as caught:
                with TOOLS["bootstrap_scratch"](prefix="scoped-", dir=self.dir):
                    raise test_error
            self.assertIs(caught.exception, test_error)
            self.assertIn("Scratch cleanup also failed", log.getvalue())
            with self.assertRaises(PermissionError) as caught:
                with TOOLS["bootstrap_scratch"](prefix="scoped-", dir=self.dir):
                    pass
            self.assertIs(caught.exception, cleanup_error)


if __name__ == "__main__":
    unittest.main()
