"""Exercise the exact same safe UTC API fixture in native and IR artifacts."""
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory

ROOT = Path(__file__).resolve().parents[1]
SOURCE = Path("tests/fixtures/time_timestamp.zcr")


def verify(argv, work, env):
    p = subprocess.run(argv, cwd=work, env=env, capture_output=True, timeout=15)
    if (p.returncode, p.stdout, p.stderr) != (0, b"", b""):
        raise AssertionError((argv, p.returncode, p.stdout, p.stderr))


def exercise(compiler, root, target, work, source, *, build, env=None):
    for suffix, flags in (("default", ()), ("opt", ("--opt",))):
        name = "time-timestamp-" + suffix
        verify([build(name, source, *flags)], work, env)
        ir = work / (name + ".ir")
        p = subprocess.run(
            [compiler, source.as_posix(), "--safe", "--emit=ir", "--target=" + target,
             "--stdlib-root=" + (root / "lib").as_posix(), *flags],
            cwd=root, env=env, capture_output=True, timeout=90)
        if p.returncode or p.stderr or not p.stdout:
            raise AssertionError((name, "IR emission", p.returncode, p.stderr))
        ir.write_bytes(p.stdout)
        verify([sys.executable, "-I", "-B", ROOT / "ir/interp.py", ir], work, env)
        print(f"STD TIME UTC PASS: native and IR {suffix}", flush=True)


def main():
    # Native install / selected target are explicit for the standalone runner.
    compiler, target = sys.argv[1:]
    exe_suffix = ".exe" if sys.platform == "win32" else ""
    with TemporaryDirectory(prefix="utc-timestamp ") as directory:
        work = Path(directory)

        def build(name, source, *flags):
            exe = work / (name + exe_suffix)
            subprocess.run([ROOT / "bin/zincar", "build", source, "--safe",
                            "--target=" + target, *flags, "-o", exe],
                           cwd=ROOT, check=True, timeout=90)
            return exe

        exercise(Path(compiler).resolve(), ROOT, target, work, SOURCE,
                 build=build)


if __name__ == "__main__":
    main()
