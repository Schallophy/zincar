"""Private bootstrap/test scratch; no validation retries or global changes."""
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
import stat
import sys
import tempfile
from time import monotonic, sleep


def windows_arm64_python():
    # Cold children have a minimal environment and might not have WMI.
    if os.name != "nt":
        return False
    with Path(sys.executable).open("rb") as executable:
        dos = executable.read(64)
        if len(dos) != 64 or dos[:2] != b"MZ":
            return False
        executable.seek(int.from_bytes(dos[60:64], "little"))
        return executable.read(6) == b"PE\0\0\x64\xaa"


def cleanup_windows_arm64_scratch(root):
    """After child processes have exited, allow a bounded image release delay."""
    deadline = None
    delays = (0.02, 0.05, 0.1, 0.2, 0.4, 0.8, 1.0)

    def transient(error):
        return isinstance(error, PermissionError) and getattr(error, "winerror", None) in (5, 32)

    def onerror(operation, name, exc_info):
        nonlocal deadline
        error = exc_info[1]
        path = Path(name)
        if operation is not os.unlink or path.suffix.lower() != ".exe" or not transient(error):
            raise error
        entry = path.lstat()
        if not stat.S_ISREG(entry.st_mode) or (
                getattr(entry, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT):
            raise error
        if deadline is None:
            deadline = monotonic() + 3.0
        for attempt, delay in enumerate(delays, 1):
            if deadline - monotonic() < delay:
                break
            sleep(delay)
            try:
                path.unlink()
            except PermissionError as exc:
                if not transient(exc):
                    raise
                error = exc
            else:
                print(f"Bootstrap scratch cleanup: released {path.name} after {attempt} retries", flush=True)
                return
        raise error

    # Let shutil do traversal and junction handling; only its unlink errors
    # for regular private executables qualify, never files in a caller tree.
    shutil.rmtree(root, onerror=onerror)


@contextmanager
def bootstrap_scratch(*, prefix, dir=None):
    if not windows_arm64_python():
        with tempfile.TemporaryDirectory(prefix=prefix, dir=dir) as path:
            yield path
        return
    path = tempfile.mkdtemp(prefix=prefix, dir=dir)
    try:
        yield path
    except BaseException:
        try:
            cleanup_windows_arm64_scratch(path)
        except OSError as exc:
            # Preserve the original failed validation. This run still fails.
            print(f"Scratch cleanup also failed while propagating an earlier error: {exc}",
                  file=sys.stderr, flush=True)
        raise
    else:
        cleanup_windows_arm64_scratch(path)
