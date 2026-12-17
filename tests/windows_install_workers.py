"""Bounded native Windows source-install test workers."""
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
def scratch():
    """Use short private siblings; preserve Windows paths with spaces and !."""
    preferred = os.environ.get("RUNNER_TEMP")
    base = Path(preferred).resolve(strict=True) if preferred else None
    with tempfile.TemporaryDirectory(prefix="Zi !-", dir=base) as directory:
        yield Path(directory).resolve(strict=True)


def run_lanes(script, roots, *, parallel=True, timeout=900, job_factory=Job):
    """Run the same two lanes in serial or concurrently, never sharing roots."""
    roles = ("core", "native")
    if set(roots) != set(roles):
        raise ValueError("expected the installed core and native lanes")
    roots = {role: path.resolve(strict=True) for role, path in roots.items()}
    primary, secondary = (roots[role] for role in roles)
    if primary == secondary or primary in secondary.parents or secondary in primary.parents:
        raise ValueError("installed Windows lanes must use separate source and publication roots")
    started = monotonic()
    deadline = started + timeout
    with scratch() as controls, job_factory() as job:
        workers = []
        spans = {}

        def start(role):
            tmp = controls / role
            tmp.mkdir()
            env = {**os.environ, "TEMP": str(tmp), "TMP": str(tmp), "TMPDIR": str(tmp)}
            log = controls / f"{role}.log"
            args = [sys.executable, "-I", "-B", str(script), "--installed-lane", role, str(roots[role])]
            with log.open("wb") as stream:
                proc = subprocess.Popen(args, cwd=roots[role], env=env, stdin=subprocess.PIPE,
                                        stdout=stream, stderr=subprocess.STDOUT)
            workers.append((role, proc, log, monotonic()))
            try:
                job.assign(proc.pid)
                with proc.stdin:
                    proc.stdin.write(b"RUN\n")
            except BaseException:
                if proc.poll() is None:
                    proc.kill()
                raise

        def wait(pending):
            while pending:
                for worker in pending[:]:
                    role, proc, _, beginning = worker
                    result = proc.poll()
                    if result is None:
                        continue
                    pending.remove(worker)
                    spans[role] = monotonic() - beginning
                    if result:
                        raise ValueError(f"Windows installed {role} lane failed (exit {result})")
                if pending:
                    if monotonic() >= deadline:
                        raise TimeoutError("Windows installed verification exceeded the worker deadline")
                    sleep(0.025)

        try:
            for role in roles:
                start(role)
                if not parallel:
                    wait(workers[-1:])
            if parallel:
                wait(workers[:])
            elapsed = monotonic() - started
        finally:
            # Stop all descendants before the scratch directories are removed.
            job.__exit__()
            for _, proc, _, _ in workers:
                proc.wait(timeout=15)
            for role, _, log, _ in workers:
                print(f"--- Windows installed {role} lane ---", flush=True)
                print(log.read_text(encoding="utf-8", errors="replace"), end="", flush=True)
    mode = "parallel" if parallel else "serial"
    print(f"WINDOWS INSTALL PASS {mode} lanes ({elapsed:.3f}s wall, "
          f"core {spans['core']:.3f}s, native {spans['native']:.3f}s)", flush=True)
    return spans, elapsed
