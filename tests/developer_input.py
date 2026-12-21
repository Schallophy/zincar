"""Verify the real installed CLI's benchmark payload against Python's oracle."""
import os
from pathlib import Path
import random
import subprocess

ROOT = Path(__file__).resolve().parents[1]
TOOL = Path("bench/developer_input.zcr")


def exercise(root, cli, *, env=None):
    import tempfile
    with tempfile.TemporaryDirectory(prefix="zincar-dev-input-",
                                     dir=root if os.name == "nt" else None) as tmp:
        binary = Path(tmp) / ("developer_input.exe" if os.name == "nt" else "developer_input")
        output = binary.relative_to(root).as_posix() if os.name == "nt" else str(binary)
        subprocess.run([*cli, "build", TOOL, "--safe", "--module-source", "lib/decimal.zcr",
                        "-o", output], cwd=root, env=env, check=True, timeout=90)

        def invoke(*args, stdout=subprocess.PIPE):
            return subprocess.run([str(binary), *args], cwd=root, env=env,
                                  stdout=stdout, stderr=subprocess.PIPE, timeout=30)

        # Exercise empty, MT refresh, output block, multiple block, signed
        # magnitude, and multi-limb seed boundaries against the old generator.
        for count, seed in ((0, 0), (625, 42), (4096, -42), (4097, 2**64 + 7),
                            (65537, 7), (31, 2**20000 + 9)):
            rng = random.Random(seed)
            expected = bytes(rng.getrandbits(8) for _ in range(count))
            result = invoke(str(count), format(abs(seed), "x"))
            assert (result.returncode, result.stderr) == (0, b""), result
            assert result.stdout == expected, (count, seed.bit_length())

        for args in ((), ("5",), ("-1", "0"), ("9223372036854775808", "0"),
                     ("4", ""), ("4", "1g"), ("4", "42", "extra")):
            result = invoke(*args)
            assert (result.returncode, result.stdout) == (2, b""), result
            assert result.stderr.startswith(b"usage: zincar run "), result

        if Path("/dev/full").exists():
            with open("/dev/full", "wb") as dest:
                result = invoke("1", "0", stdout=dest)
            assert (result.returncode, result.stderr) == (
                1, b"developer_input: cannot write payload\n"
            ), result


if __name__ == "__main__":
    cli = ([Path(os.environ["SystemRoot"]) / "System32/cmd.exe", "/d", "/v:off", "/c",
            r"bin\zincar.cmd"] if os.name == "nt" else [ROOT / "bin/zincar"])
    exercise(ROOT, cli)
    print("DEVELOPER INPUT PASS: exact previous payload, arguments and I/O errors")
