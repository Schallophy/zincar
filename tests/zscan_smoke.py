"""Exercise the public zscan CLI, with reusable fixtures for Windows CI."""

import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]


def exercise(exe, cwd, temp, label, env=None):
    root = temp / "\u626b\u63cf root"
    below = root / "alpha"
    below.mkdir(parents=True)
    outside = temp / "outside"
    outside.mkdir()
    text = "aaab"
    cases = {
        "alpha.txt": b"aaab\naaab\n",    # one row per file, not per match
        "alpha/a.txt": b"aaab",
        "alpha/no-match.txt": b"aaaaa",
        "alpha/b.TXT": b"aaab",          # extension is case-sensitive
        "other.bin": b"aaab",
        "space and \u5b57.txt": b"prefix aaab",
        "\u754c.txt": b"aaab",
        "alpha/cross.txt": b"a" * 16384 + b"aab",
        "alpha/data.txt": b"\0aaab\0",   # literal bytes, not NUL-terminated file contents
    }
    for name, body in cases.items():
        (root / name).write_bytes(body)
    (outside / "not-under-root.txt").write_bytes(b"aaab")
    try:
        (root / "linked-dir").symlink_to(outside, target_is_directory=True)
    except (OSError, NotImplementedError):
        print(f"SKIP: {label}: directory symlink unavailable")
    try:
        (root / "linked.txt").symlink_to(outside / "not-under-root.txt")
    except (OSError, NotImplementedError):
        print(f"SKIP: {label}: file symlink unavailable")

    def run(*args, work=cwd):
        r = subprocess.run([exe, *args], cwd=work, env=env, capture_output=True, timeout=15)
        return r.returncode, r.stdout, r.stderr

    # A junction does not need symlink privileges on typical Windows CI.
    junction = root / "junction"
    made_junction = False
    if os.name == "nt":
        shell = Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe"
        created = subprocess.run([shell, "/d", "/v:off", "/c", "mklink", "/J",
                                  "junction", r"..\outside"],
                                 cwd=root, env=env, capture_output=True, timeout=15)
        made_junction = created.returncode == 0
        if not made_junction:
            if os.environ.get("GITHUB_ACTIONS") == "true":
                raise AssertionError(f"{label}: CI could not create an NTFS junction: "
                                     f"{created.stderr!r}")
            print(f"SKIP: {label}: directory junction unavailable")

    expected = (
        "alpha.txt\nalpha/a.txt\nalpha/cross.txt\nalpha/data.txt\n"
        "space and \u5b57.txt\n\u754c.txt\n"
    ).encode()
    try:
        result = run(text, root)
    finally:
        if made_junction:
            junction.rmdir()
    assert result == (0, expected, b""), (label, result)
    if made_junction:
        print(f"PASS: {label}: zscan skips directory junction")
    assert run(text, root.name, work=temp) == (0, expected, b""), label
    assert run("inexistent", root) == (1, b"", b""), label
    assert run("x" * 4096, root) == (1, b"", b""), label
    assert run("x" * 4097, root) == (
        2, b"", b"zscan: search text exceeds 4096 bytes\n"
    ), label
    assert run("", root / "alpha") == (0, b"a.txt\ncross.txt\ndata.txt\nno-match.txt\n", b""), label
    for args in ((), (text,), (text, ""), (text, root, "extra")):
        usage = run(*args)
        assert usage == (2, b"", b"usage: zscan TEXT DIR\n"), (label, args, usage)
    missing = root / "missing"
    error = run(text, missing)
    assert error == (2, b"", b"zscan: cannot open directory: " + str(missing).encode() + b"\n"), (
        label, error
    )
    not_directory = run(text, root / "alpha.txt")
    assert not_directory[:2] == (2, b"") and b"directory" in not_directory[2], (
        label, not_directory
    )

    if os.name != "nt":
        blocked = root / "blocked.txt"
        blocked.write_bytes(b"aaab")
        try:
            blocked.chmod(0)
            if not os.access(blocked, os.R_OK):
                error = run(text, root)
                msg = b"zscan: cannot read file: " + str(blocked).encode() + b"\n"
                assert error == (2, b"", msg), (label, error)
        finally:
            blocked.chmod(0o600)
            blocked.unlink()

    print(f"PASS: {label}: zscan recursion, byte ordering and errors")


    # Reverse creation order; fixed-width increasing names give the expected
    # byte order without relying on another sort. Relative root keeps Windows
    # path lengths independent of the runner's temporary directory prefix.
    many = temp / "many matches"
    many.mkdir()
    count = 8240
    names = [f"path-{i:05d}-{'x' * 119}.txt" for i in range(count)]
    for name in reversed(names):
        (many / name).write_bytes(b"aaab")
    expected_many = ("\n".join(names) + "\n").encode()
    if len(expected_many) <= 1048576:
        raise AssertionError("growth fixture must exceed the old path-byte limit")
    result = subprocess.run([exe, text, many.name], cwd=temp, env=env,
                            capture_output=True, timeout=60)
    if (result.returncode, result.stdout, result.stderr) != (0, expected_many, b""):
        raise AssertionError(f"{label}: growth/sort failed: status {result.returncode}, "
                             f"{len(result.stdout)} stdout bytes, stderr {result.stderr!r}")
    print(f"PASS: {label}: zscan sorts {count} matches ({len(expected_many)} output bytes)")


def main():
    with TemporaryDirectory(prefix="zincar-zscan-") as tmp:
        work = Path(tmp)
        exe = work / "zscan"
        subprocess.run([ROOT / "bin/zincar", "build", "experiments/real-project/zscan.zcr",
                        "--safe", "-o", exe], cwd=ROOT, check=True, timeout=90)
        exercise(exe, ROOT, work, "native")


if __name__ == "__main__":
    main()
