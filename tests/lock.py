"""Shared two-process runtime test for std:lock.

Runs on Linux, macOS and Windows through core_acceptance.py's native runner.
The same executable is used for holder and contender processes; the single
holder process is killed abruptly with Process.kill()/TerminateProcess to prove
the OS closes its descriptors and releases the open-file-description lock once
no shared descriptor remains (a surviving forked child would still keep it).
"""
from pathlib import Path
import queue
import subprocess
import threading


def _read_line(proc, what, timeout=15):
    q = queue.Queue()

    def read():
        q.put(proc.stdout.readline())

    threading.Thread(target=read, daemon=True).start()
    try:
        line = q.get(timeout=timeout)
    except queue.Empty as exc:
        raise AssertionError(f"{what}: no output within {timeout}s") from exc
    if line == "":
        err = proc.stderr.read() if proc.stderr is not None else ""
        raise AssertionError(f"{what}: process exited without output; stderr={err!r}")
    return line.strip()


def _try(exe, path, work, env):
    p = subprocess.run([str(exe), str(path), "t"], cwd=work, env=env,
                       capture_output=True, text=True, timeout=15)
    if p.returncode != 0:
        raise AssertionError(("try failed", p.returncode, p.stdout, p.stderr))
    return p.stdout.strip()


def _start_hold(exe, path, work, env):
    p = subprocess.Popen([str(exe), str(path), "h"], cwd=work, env=env,
                         stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    line = _read_line(p, "holder")
    if line != "acquired":
        p.kill()
        raise AssertionError(("holder did not acquire", line))
    return p


def _stop(proc):
    if proc is None:
        return
    if proc.poll() is None:
        proc.kill()
        try:
            proc.wait(timeout=5)
        except Exception:
            pass
    for stream in (proc.stdin, proc.stdout, proc.stderr):
        try:
            if stream is not None:
                stream.close()
        except Exception:
            pass


def exercise(exe, work, env=None):
    lock_path = work / "operation.lock"
    holders = []
    try:
        # Real I/O errors are reported as Error, never Busy: a missing parent
        # directory cannot create the lock file.
        missing = work / "missing parent" / "operation.lock"
        if _try(exe, missing, work, env) != "error":
            raise AssertionError("missing parent must report Error, not Busy")
        if missing.exists():
            raise AssertionError("failed acquire created a file")

        # Contention, explicit close while the holder process stays alive, and reacquire.
        holder = _start_hold(exe, lock_path, work, env)
        holders.append(holder)
        if not lock_path.exists():
            raise AssertionError("acquire did not create the lock file")
        if _try(exe, lock_path, work, env) != "busy":
            raise AssertionError("second process must observe Busy")
        holder.stdin.write("c")
        holder.stdin.flush()
        if _read_line(holder, "release") != "released":
            raise AssertionError("holder did not report release after close")
        if holder.poll() is not None:
            raise AssertionError("holder exited before stdin EOF")
        if not lock_path.exists():
            raise AssertionError("release unlinked the lock file")
        if _try(exe, lock_path, work, env) != "acquired":
            raise AssertionError("lock was not reacquirable after handle close")
        holder.stdin.write("x")
        holder.stdin.flush()
        if holder.wait(timeout=10) != 0:
            raise AssertionError("holder did not exit cleanly")
        _stop(holder)
        holders.remove(holder)

        # Normal process exit without explicit close also releases the handle lock.
        dropper = subprocess.Popen([str(exe), str(lock_path), "d"], cwd=work, env=env,
                                   stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            if _read_line(dropper, "dropper") != "acquired":
                raise AssertionError("dropper did not acquire")
            if dropper.wait(timeout=10) != 0:
                raise AssertionError("dropper did not exit cleanly")
        finally:
            _stop(dropper)
        if not lock_path.exists():
            raise AssertionError("process exit unlinked the lock file")
        if _try(exe, lock_path, work, env) != "acquired":
            raise AssertionError("lock was not reacquirable after process exit")

        # Forceful termination: the OS closes the open handle, releasing the lock.
        victim = _start_hold(exe, lock_path, work, env)
        holders.append(victim)
        if _try(exe, lock_path, work, env) != "busy":
            raise AssertionError("victim lock was not exclusive")
        victim.kill()
        victim.wait(timeout=10)
        _stop(victim)
        holders.remove(victim)
        if not lock_path.exists():
            raise AssertionError("forced termination unlinked the lock file")
        if _try(exe, lock_path, work, env) != "acquired":
            raise AssertionError("lock was not reacquirable after forced termination")
    finally:
        for holder in holders:
            _stop(holder)
    print("STD LOCK PASS: contention, close release, clean exit, forced-kill reacquire, error distinction",
          flush=True)
