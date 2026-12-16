"""Two-process std:append test through the IR interpreter (Linux, macOS, Windows).

The driver sends both real interpreter processes past an append handle, then
verifies the original binary prefix and every fixed-size binary record byte for
byte. It does not merely count lines and allows any interleaving of the two
producers while preserving each producer's record order.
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


def _escape(path):
    return path.as_posix().replace("\\", "\\\\").replace('"', '\\"')


def exercise(python, root, work, env=None):
    root = Path(root).resolve()
    work = Path(work)
    text = (root / "tests/fixtures/append_ir.ir").read_text(encoding="utf-8")
    target = work / "interpreter append binary.log"
    bad = work / "missing parent" / "interpreter append.log"
    prefix = b"original\x00\xff\r\nheader bytes\n"
    target.write_bytes(prefix)
    ir_file = work / "append_ir_test.ir"
    ir_file.write_text(
        text.replace("__APPEND_PATH__", _escape(target))
            .replace("__BAD_PATH__", _escape(bad)),
        encoding="utf-8")
    interp = str(root / "ir/interp.py")

    procs = []
    try:
        for tag in ("0", "1"):
            p = subprocess.Popen(
                [python, "-I", "-B", interp, str(ir_file), tag],
                cwd=work, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                stderr=subprocess.PIPE, text=True)
            procs.append(p)
            if _read_line(p, f"append interpreter {tag}") != "ready":
                raise AssertionError(("append interpreter did not become ready", tag))
        for p in procs:
            p.stdin.write("g")
            p.stdin.flush()
        for tag, p in zip(("0", "1"), procs):
            out, err = p.communicate(timeout=30)
            if p.returncode != 0:
                raise AssertionError(("append interpreter failed", tag, p.returncode, out, err))
    finally:
        for p in procs:
            _stop(p)

    data = target.read_bytes()
    if not data.startswith(prefix):
        raise AssertionError(("interpreter append altered original bytes", data[:len(prefix) + 16]))
    tail = data[len(prefix):]
    record_size = 16
    count = 128
    if len(tail) != 2 * count * record_size:
        raise AssertionError(("interpreter append total byte length mismatch", len(tail)))
    suffix = (0x0102030405060708).to_bytes(8, "little")
    next_seq = [0, 0]
    for offset in range(0, len(tail), record_size):
        chunk = tail[offset:offset + record_size]
        tag = chunk[0]
        if tag == 65:
            which = 0
        elif tag == 66:
            which = 1
        else:
            raise AssertionError(("bad interpreter record tag", offset, chunk.hex()))
        seq = next_seq[which]
        expected = bytes([tag, seq, 0, 255, 13, 10, 0, 0]) + suffix
        if chunk != expected:
            raise AssertionError(("interpreter record byte mismatch", offset, chunk.hex(),
                                  expected.hex()))
        next_seq[which] += 1
        if next_seq[which] > count:
            raise AssertionError(("duplicate/extra interpreter record", offset, which))
    if next_seq != [count, count]:
        raise AssertionError(("missing interpreter records", next_seq))

    error_rc = subprocess.run(
        [python, "-I", "-B", interp, str(ir_file), "2"],
        cwd=work, env=env, capture_output=True, text=True, timeout=15)
    if error_rc.returncode != 2:
        raise AssertionError(("interpreter missing-parent must return -ENOENT", error_rc.returncode,
                              error_rc.stdout, error_rc.stderr))
    if bad.exists() or bad.parent.exists():
        raise AssertionError("failed interpreter append created a file/directory")
    print("STD APPEND IR PASS: two interpreter processes byte-exact binary records + ENOENT",
          flush=True)
