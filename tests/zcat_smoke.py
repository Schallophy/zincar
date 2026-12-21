"""Build the safe zcat example and check native streaming and errors."""
from pathlib import Path
import os
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def exercise(binary, work, env=None):
    def run(*args, **kwargs):
        return subprocess.run([str(binary), *args], cwd=work, env=env, **kwargs)

    body = bytes(range(256)) * 321  # 82,176 bytes; beyond the whole-file example
    (work / "large file").write_bytes(body)
    (work / "tail").write_bytes(b"\x00tail\r\n")
    (work / "empty").write_bytes(b"")
    good = run("large file", "empty", "tail", capture_output=True)
    assert (good.returncode, good.stdout, good.stderr) == (0, body + b"\x00tail\r\n", b"")
    missing = run("tail", "missing", "large file", capture_output=True)
    assert missing.returncode == 1 and missing.stdout == b"\x00tail\r\n"
    assert missing.stderr == b"zcat: copy failed:\nmissing\n"
    usage = run(capture_output=True)
    assert usage.returncode == 2 and usage.stderr == b"usage: zcat FILE...\n"
    if os.name != "nt":
        (work / "directory").mkdir()
        failed = run("directory", capture_output=True)
        assert failed.returncode == 1 and b"directory" in failed.stderr
        with open(work / "tail", "rb") as readonly:
            failed = run("large file", stdout=readonly, stderr=subprocess.PIPE)
        assert failed.returncode == 1 and b"large file" in failed.stderr
    print("zcat: native streaming, binary fidelity and errors passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        work = Path(directory)
        binary = work / ("zcat.exe" if os.name == "nt" else "zcat")
        if os.name == "nt":
            cli = ["cmd.exe", "/d", "/c", "bin\\zincar.cmd"]
        else:
            cli = ["./bin/zincar"]
        subprocess.run(
            [*cli, "build", "examples/zcat.zcr", "-o", str(binary), "--safe",
             "--module-source", "lib/stream.zcr"],
            cwd=ROOT, check=True,
        )
        exercise(binary, work)
