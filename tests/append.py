"""Shared append-write acceptance test for Linux, macOS and Windows.

Covers first creation, preserving existing bytes, two processes appending short
records without lost lines, and I/O errors (missing parent / directory). It
does not assert atomicity of a record spanning multiple writes.
"""
from pathlib import Path
import subprocess


def _run(exe, args, work, env):
    p = subprocess.run([str(exe), *[str(a) for a in args]], cwd=work, env=env,
                       capture_output=True, text=True, timeout=15)
    if p.returncode != 0:
        raise AssertionError(("append fixture failed", args, p.returncode, p.stdout, p.stderr))


def exercise(exe, work, env=None):
    created = work / "append created.log"
    _run(exe, [created, "one"], work, env)
    if created.read_bytes() != b"one\n":
        raise AssertionError(("first append did not create exact content", created.read_bytes()))

    existing = work / "append existing.log"
    prefix = b"seed bytes without newline"
    existing.write_bytes(prefix)
    _run(exe, [existing, "one"], work, env)
    if existing.read_bytes() != prefix + b"one\n":
        raise AssertionError(("append did not preserve existing bytes", existing.read_bytes()))

    concurrent = work / "append concurrent.log"
    pa = subprocess.Popen([str(exe), str(concurrent), "A"], cwd=work, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    pb = subprocess.Popen([str(exe), str(concurrent), "B"], cwd=work, env=env,
                          stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    out_a, err_a = pa.communicate(timeout=15)
    out_b, err_b = pb.communicate(timeout=15)
    if pa.returncode != 0 or pb.returncode != 0:
        raise AssertionError(("concurrent append failed", pa.returncode, out_a, err_a,
                              pb.returncode, out_b, err_b))
    data = concurrent.read_bytes()
    lines = data.decode("ascii").splitlines()
    if len(data) != 256 * 2 or len(lines) != 256:
        raise AssertionError(("concurrent append length mismatch", len(data), len(lines)))
    if lines.count("A") != 128 or lines.count("B") != 128:
        raise AssertionError(("lost or duplicated records", lines.count("A"), lines.count("B")))
    if any(line not in ("A", "B") for line in lines):
        raise AssertionError("interleaved/corrupt short record")

    missing = work / "missing parent" / "append.log"
    _run(exe, [missing, "ioerr"], work, env)
    if missing.exists():
        raise AssertionError("failed append created a file")
    if missing.parent.exists():
        raise AssertionError("failed append created the parent directory")

    _run(exe, [work, "ioerr"], work, env)

    print("STD APPEND PASS: first create, preserve bytes, two-process short records, I/O errors",
          flush=True)
