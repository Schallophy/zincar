"""Disposable Windows installed-contract A/B workers, never a production CI gate."""
from contextlib import contextmanager
import ctypes
from ctypes import wintypes
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from time import monotonic, sleep


class Job:
    """Keep every descendant inside a bounded Windows Job Object.

    A child blocks on stdin until assigned, so it cannot spawn ahead of the job.
    Closing the job kills descendants as well as the lane wrapper on failure.
    """

    def __enter__(self):
        api = ctypes.WinDLL("kernel32", use_last_error=True)

        class Basic(ctypes.Structure):
            _fields_ = [("per_process", ctypes.c_int64), ("per_job", ctypes.c_int64),
                        ("flags", wintypes.DWORD), ("minimum_ws", ctypes.c_size_t),
                        ("maximum_ws", ctypes.c_size_t), ("active_limit", wintypes.DWORD),
                        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                        ("schedule", wintypes.DWORD)]

        class Extended(ctypes.Structure):
            _fields_ = [("basic", Basic), ("io", ctypes.c_uint64 * 6),
                        ("limits_and_peaks", ctypes.c_size_t * 4)]

        for name, args in (
            ("CreateJobObjectW", [ctypes.c_void_p, wintypes.LPCWSTR]),
            ("SetInformationJobObject", [wintypes.HANDLE, ctypes.c_int,
                                         ctypes.c_void_p, wintypes.DWORD]),
            ("AssignProcessToJobObject", [wintypes.HANDLE, wintypes.HANDLE]),
            ("OpenProcess", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]),
            ("CloseHandle", [wintypes.HANDLE]),
        ):
            func = getattr(api, name)
            func.argtypes = args
            func.restype = wintypes.HANDLE if name in ("CreateJobObjectW", "OpenProcess") else wintypes.BOOL
        self.api = api
        self.handle = api.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = Extended()
        info.basic.flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not api.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            error = ctypes.get_last_error()
            self.__exit__()
            raise ctypes.WinError(error)
        return self

    def assign(self, pid):
        # Assignment requires PROCESS_SET_QUOTA and PROCESS_TERMINATE.
        process = self.api.OpenProcess(0x0100 | 0x0001, False, pid)
        if not process:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            if not self.api.AssignProcessToJobObject(self.handle, process):
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            self.api.CloseHandle(process)

    def __exit__(self, *_):
        if self.handle:
            self.api.CloseHandle(self.handle)
            self.handle = None


@contextmanager
def scratch_arm():
    """Allocate near the runner temp root, never below the synthetic checkout."""
    preferred = os.environ.get("RUNNER_TEMP")
    base = Path(preferred).resolve(strict=True) if preferred else None
    with tempfile.TemporaryDirectory(prefix="zw", dir=base) as directory:
        yield Path(directory).resolve(strict=True) / "w"


def run_lanes(script, source, scratch, receipt, merge, parallel, *, timeout=900, job_factory=Job):
    """Run identical real native lanes. Distinct roots/env/logs even in serial."""
    roles = ("core", "native")
    workers = []
    started = monotonic()
    deadline = started + timeout
    scratch.mkdir()
    status = {}
    elapsed = None
    with job_factory() as job:
        try:
            def start(role):
                root = (scratch / role)
                root.mkdir()
                root = root.resolve(strict=True)
                tmp = root / "t"
                tmp.mkdir()
                print(f"WINDOWS CONTRACT lane={role} phase=worker-root temp_units="
                      f"{len(str(tmp).encode('utf-16-le')) // 2}", flush=True)
                env = dict(os.environ, TEMP=str(tmp), TMP=str(tmp), TMPDIR=str(tmp),
                           ZINCAR_TEST_COFF="1", BOOTSTRAP_DIR="")
                path = root / "worker.log"
                args = [sys.executable, "-I", "-B", str(script), "--windows-lane",
                        role, str(source), str(receipt), merge]
                with path.open("wb") as log:
                    proc = subprocess.Popen(args, cwd=root, env=env, stdin=subprocess.PIPE,
                                            stdout=log, stderr=subprocess.STDOUT)
                workers.append((role, proc, path, monotonic()))
                try:
                    job.assign(proc.pid)
                    proc.stdin.write(b"RUN\n")
                    proc.stdin.close()
                except BaseException:
                    if proc.poll() is None:
                        proc.kill()
                    raise

            def wait(pending):
                while pending:
                    for role, proc, path, began in pending[:]:
                        result = proc.poll()
                        if result is None:
                            continue
                        status[role] = (result, monotonic() - began)
                        pending.remove((role, proc, path, began))
                        if result:
                            raise ValueError(f"Windows installed contract lane {role} failed: {result}")
                    if pending:
                        if monotonic() >= deadline:
                            raise TimeoutError("Windows installed contract lanes timed out")
                        sleep(0.025)

            for role in roles:
                start(role)
                if not parallel:
                    wait(workers[-1:])
            if parallel:
                wait(workers[:])
            elapsed = monotonic() - started
        finally:
            # Kill descendants before printing logs, including on failure.
            job.__exit__()
            for _, proc, _, _ in workers:
                proc.wait(timeout=15)
            for role, _, path, _ in workers:
                print(f"--- Windows contract {role} ({'concurrent' if parallel else 'serial'}) ---",
                      flush=True)
                print(path.read_text(encoding="utf-8", errors="replace"), end="", flush=True)
    return status, elapsed
