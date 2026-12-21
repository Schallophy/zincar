"""Check the epoch-millisecond tool through the installed script launcher."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
TOOL = Path("tools/now_ms.zcr")
NS_PER_MS = 1_000_000


def run(root, cli, tool, *args, env=None):
    return subprocess.run([*cli, "run", tool, *args], cwd=root, env=env,
                          capture_output=True, timeout=30)


def exercise(root, cli, *args, env=None):
    """One sample, usable with a relocated source-installed toolchain."""
    before = time.time_ns() // NS_PER_MS
    result = run(root, cli, TOOL, *args, env=env)
    after = time.time_ns() // NS_PER_MS
    assert result.returncode == 0 and result.stderr == b"", result
    # No leading zeroes, spaces, CR or extra lines.
    assert re.fullmatch(rb"(?:0|-?[1-9][0-9]*)\n", result.stdout), result
    assert min(before, after) <= int(result.stdout) <= max(before, after), result


def sampled_clock(cli, work):
    # Replace just the clock source, not the utility's conversion or output.
    tool = work / "now_ms.zcr"
    text = (ROOT / TOOL).read_text(encoding="utf-8")
    assert text.count("use std.time") == 1
    tool.write_text(text.replace("use std.time", "use time"), encoding="utf-8")
    sample = work / "sample.zcr"
    exe = work / ("now_ms.exe" if os.name == "nt" else "now_ms")

    def path_arg(path):
        return path.relative_to(ROOT).as_posix() if os.name == "nt" else str(path)

    def fixture(expression):
        sample.write_text(
            "module time;\n"
            "pub enum TimestampResult { Ok(i64, i64), Error(i64, i64) }\n"
            "pub fn utc_now() self::TimestampResult {\n"
            f"    return self::TimestampResult.{expression};\n"
            "}\n", encoding="ascii")
        build = subprocess.run(
            [*cli, "build", path_arg(tool), "--safe", "--module-source",
             path_arg(sample), "-o", path_arg(exe)],
            cwd=ROOT, capture_output=True, timeout=60)
        assert (build.returncode, build.stderr) == (0, b""), build
        return subprocess.run([exe], cwd=work, capture_output=True, timeout=30)

    for seconds, nanos in ((-62_167_219_200, 0), (-2, 999_999_999),
                           (-1, 999_999_999), (0, 0), (0, 999_999), (0, 1_000_000),
                           (1, 234_567_890), (253_402_300_799, 999_999_999)):
        result = fixture(f"Ok({seconds}, {nanos})")
        ns = seconds * 1_000_000_000 + nanos
        expected = f"{ns // NS_PER_MS}\n".encode("ascii")
        assert (result.returncode, result.stdout, result.stderr) == (0, expected, b""), result
    result = fixture("Error(-95, -1)")
    assert (result.returncode, result.stdout, result.stderr) == (
        1, b"", b"now_ms: cannot read UTC clock\n"
    ), result


def main():
    windows = os.name == "nt"
    cli = ([Path(os.environ["SystemRoot"]) / "System32/cmd.exe", "/d", "/v:off", "/c",
            r"bin\zincar.cmd"] if windows else [ROOT / "bin/zincar"])
    exercise(ROOT, cli)
    exercise(ROOT, cli, "--opt", "--", "ignored argument")
    with tempfile.TemporaryDirectory(prefix="zincar now ms ", dir=ROOT if windows else None) as temp:
        sampled_clock(cli, Path(temp))
    # Linux supplies an otherwise-valid descriptor that always fails writes.
    full = Path("/dev/full")
    if full.exists():
        with full.open("wb") as dest:
            result = subprocess.run([*cli, "run", TOOL], cwd=ROOT, stdout=dest,
                                    stderr=subprocess.PIPE, timeout=30)
        assert (result.returncode, result.stderr) == (1, b"now_ms: cannot write timestamp\n"), result
    print("NOW MS PASS: real-time bounds, exact LF/decimal output, floor and I/O errors")


if __name__ == "__main__":
    main()
