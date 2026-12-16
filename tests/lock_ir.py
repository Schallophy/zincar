"""Two-process std:lock test through the IR interpreter (runs on all three CI platforms)."""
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
        raise AssertionError(f"{what}: exited without output; stderr={err!r}")
    return line.strip()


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


def exercise(python, root, work, env=None):
    root = Path(root).resolve()
    text = (root / "tests/fixtures/lock_ir.ir").read_text(encoding="utf-8")
    lock_path = work / "interp operation.lock"
    escaped = lock_path.as_posix().replace("\\", "\\\\").replace('"', '\\"')
    ir_file = work / "lock_ir_test.ir"
    ir_file.write_text(text.replace("__LOCK_PATH__", escaped), encoding="utf-8")
    interp = str(root / "ir/interp.py")

    def try_once():
        p = subprocess.run([python, "-I", "-B", interp, str(ir_file), "1"],
                           cwd=work, env=env, capture_output=True, text=True, timeout=15)
        if p.returncode not in (0, 10):
            raise AssertionError(("interpreter try failed", p.returncode, p.stdout, p.stderr))
        return p.stdout.strip()

    holders = []
    try:
        holder = subprocess.Popen([python, "-I", "-B", interp, str(ir_file), "0"],
                                  cwd=work, env=env, stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        holders.append(holder)
        if _read_line(holder, "interpreter holder") != "acquired":
            raise AssertionError("interpreter holder did not acquire")
        if try_once() != "busy":
            raise AssertionError("interpreter contender must observe Busy, not Error")
        holder.kill()
        holder.wait(timeout=10)
        _stop(holder)
        holders.remove(holder)
        if try_once() != "acquired":
            raise AssertionError("interpreter lock was not reacquirable after forced exit")
        print("STD LOCK IR PASS: interpreter Busy/acquire and forced-kill reacquire", flush=True)
    finally:
        for holder in holders:
            _stop(holder)
