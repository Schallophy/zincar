"""Verify the fixed-to-dynamic lexer boundary on the native target."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

OLD = "2026.12.16-af4dba5"
DYNAMIC = "2026.12.17-4a819fd"
OLD_LIMIT = 163_840
HISTORICAL_REFERENCE = 167_936


def verify(root, target, previous, dynamic, assembler):
    flag = f"--target={target}"
    source = "compiler/main.zcr"
    stack = "--stack=compiler"
    env = dict(os.environ)
    env.pop("RT", None)

    def run(tool, *args, cwd, expect=0):
        result = subprocess.run([str(tool), *args], cwd=cwd, env=env,
                                capture_output=True, timeout=120)
        if result.returncode != expect:
            raise ValueError(f"{tool}: expected exit {expect}, got {result.returncode}: "
                             f"{result.stdout[-500:]!r} {result.stderr[-1000:]!r}")
        return result.stdout

    def tokens(output):
        # Expanded-byte and lexer limits are "-" for this frozen dynamic anchor.
        if not re.fullmatch(rb"[0-9]+ - [0-9]+ - [0-9]+ (?:[0-9]+|-) [0-9]+ [0-9]+\r?\n", output):
            raise ValueError(f"unexpected dynamic anchor capacity report: {output!r}")
        return int(output.split()[2])

    chain = next(row.split()[2:] for row in (root / "bootstrap.lock").read_text(
        encoding="utf-8").splitlines() if row.startswith("chain = "))
    index = chain.index(DYNAMIC)
    if index == 0 or chain[index - 1] != OLD:
        raise ValueError("token transition must preserve its recorded bounded predecessor")
    snapshot = root / "bootstrap" / DYNAMIC / "src"
    with tempfile.TemporaryDirectory(prefix="zincar-token-anchor-", dir=root) as tmp:
        work = Path(tmp)
        shutil.copytree(snapshot, work, dirs_exist_ok=True)
        base = tokens(run(dynamic, source, flag, "--capacity-usage", cwd=work))
        if not 0 < base < OLD_LIMIT or HISTORICAL_REFERENCE - base < HISTORICAL_REFERENCE // 10:
            raise ValueError(f"bounded bootstrap step exceeds token headroom: {base}")
        print(f"Bootstrap {OLD} -> {DYNAMIC}: {base} tokens, "
              f"hard limit {OLD_LIMIT}, historical CI reference {HISTORICAL_REFERENCE}", flush=True)
        run(previous, source, flag, stack, cwd=work)
        # Bare integer expressions add tokens and small AST leaves; no extra
        # declarations, symbols, or branch labels per expression.
        count = (OLD_LIMIT - base) // 2 + 32
        with (work / source).open("ab") as f:
            f.write(b"\nfn token_capacity_fixture() {\n" + b"0;\n" * count + b"return 0;\n}\n")
        measured = tokens(run(dynamic, source, flag, "--capacity-usage", cwd=work))
        if measured <= OLD_LIMIT:
            raise ValueError(f"fixture did not cross the old lexer boundary: {measured}")
        old = subprocess.run([str(previous), source, flag, stack], cwd=work, env=env,
                             capture_output=True, timeout=120)
        if old.returncode <= 0 or b"too many tokens (limit 163840)" not in old.stderr + old.stdout:
            raise ValueError(f"bounded compiler did not report its lexer limit: "
                             f"exit={old.returncode}, {old.stderr[-1000:]!r}")
        (work / "successor.s").write_bytes(run(dynamic, source, flag, stack, cwd=work))
        suffix = ".exe" if target == "windows-x86_64" else ""
        successor = work / ("successor" + suffix)
        successor.write_bytes(run(assembler, "successor.s", flag, cwd=work))
        successor.chmod(0o755)
        (work / "probe.zcr").write_bytes(b"fn main() i64 { return 42; }\n")
        (work / "probe.s").write_bytes(run(successor, "probe.zcr", flag, cwd=work))
        probe = work / ("probe" + suffix)
        probe.write_bytes(run(assembler, "probe.s", flag, cwd=work))
        probe.chmod(0o755)
        run(probe, cwd=work, expect=42)
        print(f"Bootstrap token boundary: {measured} tokens; old anchor rejected, "
              "dynamic anchor built a successor which compiled a working probe", flush=True)


if __name__ == "__main__":
    target, old, new, assembler = sys.argv[1:]
    verify(Path(__file__).resolve().parents[1], target,
           *(Path(path).resolve() for path in (old, new, assembler)))
