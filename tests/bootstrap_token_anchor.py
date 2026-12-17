"""Verify frozen lexer, AST and function-table transitions on the native target."""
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
OLD_AST_LIMIT = 98_304
FUNCTION_DYNAMIC = "2026.12.17-a826ad7"
OLD_FUNCTION_LIMIT = 1024


def capacity(output):
    count, bound = rb"[0-9]+", rb"(?:[0-9]+|-)"
    layout = rb" ".join([count, bound] * 4) + rb"\r?\n"
    if not re.fullmatch(layout, output):
        raise ValueError(f"unexpected anchor capacity report: {output!r}")
    return tuple(None if field == b"-" else int(field) for field in output.split())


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

    chain = next(row.split()[2:] for row in (root / "bootstrap.lock").read_text(
        encoding="utf-8").splitlines() if row.startswith("chain = "))
    index = chain.index(DYNAMIC)
    if index == 0 or chain[index - 1] != OLD:
        raise ValueError("token transition must preserve its recorded bounded predecessor")
    snapshot = root / "bootstrap" / DYNAMIC / "src"
    with tempfile.TemporaryDirectory(prefix="zincar-token-anchor-", dir=root) as tmp:
        work = Path(tmp)
        shutil.copytree(snapshot, work, dirs_exist_ok=True)
        # Measure this actual bounded build from each exact end of the
        # immutable transition. The 10% reserve belongs to its input,
        # not arbitrary future sources compiled by a growable AST.
        bounded = capacity(run(previous, source, flag, "--capacity-usage", cwd=work))
        growing = capacity(run(dynamic, source, flag, "--capacity-usage", cwd=work))
        if (bounded[5] != OLD_AST_LIMIT or bounded[1] is None or bounded[3] != OLD_LIMIT
                or growing[5] is not None or bounded[4] != growing[4]):
            raise ValueError(f"unexpected historical AST transition: {bounded} -> {growing}")
        ast_used, ast_limit = bounded[4:6]
        if not 0 < ast_used < ast_limit or ast_limit - ast_used < ast_limit // 10:
            raise ValueError(f"bounded bootstrap step exceeds AST headroom: {ast_used}/{ast_limit}")
        print(f"Bootstrap {OLD} -> {DYNAMIC}: AST {ast_used}/{ast_limit} "
              f"({ast_limit - ast_used} free), successor is dynamic", flush=True)

        base = growing[2]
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
        measured = capacity(run(dynamic, source, flag, "--capacity-usage", cwd=work))[2]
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

        # Keep source and lexer comfortably below the OLD ceilings so a
        # rejection cannot be mistaken for an AST-boundary witness. Bound
        # each expression and each function too: neither deep recursion nor
        # a per-function limit should determine the result.
        ast_name = "ast-capacity-fixture.zcr"
        term = b"+".join([b"0"] * 128) + b";\n"
        functions = b"".join(f"fn ast_probe{i}() i64 {{\n".encode("ascii")
                             + term * 4 + b"return 0;\n}\n" for i in range(98))
        (work / ast_name).write_bytes(functions + b"fn main() i64 { return 42; }\n")
        ast_stats = capacity(run(dynamic, ast_name, flag, "--capacity-usage", cwd=work))
        if not (ast_stats[4] > OLD_AST_LIMIT and ast_stats[5] is None
                and 0 < ast_stats[2] < OLD_LIMIT
                and 0 < ast_stats[0] < bounded[1]):
            raise ValueError(f"fixture did not isolate the old AST boundary: {ast_stats}")
        argv = (ast_name, flag, stack, "--opt")
        old_ast = subprocess.run([str(previous), *argv], cwd=work, env=env,
                                 capture_output=True, timeout=120)
        if (old_ast.returncode <= 0 or old_ast.stdout
                or f"Too many AST nodes (limit {OLD_AST_LIMIT})".encode("ascii") not in old_ast.stderr):
            raise ValueError(f"old anchor did not report its AST limit: exit={old_ast.returncode}, "
                             f"{old_ast.stderr[-1000:]!r}")
        # Optimization runs only after parsing/lowering all the AST nodes.
        # It discards the unused functions and keeps the executable tiny.
        (work / "ast-probe.s").write_bytes(run(dynamic, *argv, cwd=work))
        ast_probe = work / ("ast-probe" + suffix)
        ast_probe.write_bytes(run(assembler, "ast-probe.s", flag, cwd=work))
        ast_probe.chmod(0o755)
        run(ast_probe, cwd=work, expect=42)
        print(f"Bootstrap AST boundary: {ast_stats[4]} nodes, {ast_stats[2]} tokens, "
              f"{ast_stats[0]} bytes; old anchor rejected, dynamic anchor built a "
              "native program that returned 42", flush=True)


def verify_functions(root, target, previous, dynamic, assembler):
    chain = next(row.split()[2:] for row in (root / "bootstrap.lock").read_text(
        encoding="utf-8").splitlines() if row.startswith("chain = "))
    index = chain.index(FUNCTION_DYNAMIC)
    if index == 0 or chain[index - 1] != DYNAMIC:
        raise ValueError("function transition must preserve its recorded bounded predecessor")

    flag = f"--target={target}"
    env = dict(os.environ)
    env.pop("RT", None)
    with tempfile.TemporaryDirectory(prefix="zincar-function-anchor-") as tmp:
        work = Path(tmp)
        name = "functions.zcr"
        count = 1100
        definitions = "".join(f"fn f{i}() i64 {{return 1;}}\n" for i in range(count))
        calls = "".join(f"n = n + f{i}();\n" for i in range(count))
        (work / name).write_bytes((definitions + "fn main() i64 {var n = 0;\n"
                                    + calls + f"if (n == {count}) {{return 42;}} return 1;}}\n"
                                    ).encode("ascii"))

        def run(tool, *args, status=0):
            p = subprocess.run([str(tool), *args], cwd=work, env=env,
                               capture_output=True, timeout=120)
            if status is not None and (p.returncode != status or p.stderr):
                raise ValueError(f"{tool}: expected exit {status}, got {p.returncode}: "
                                 f"{p.stdout[-500:]!r} {p.stderr[-1000:]!r}")
            return p

        # --capacity-usage lowers signatures too, so the old producer must
        # not be used to measure a program it is required to reject.
        stats = capacity(run(dynamic, name, flag, "--capacity-usage").stdout)
        size, tokens, nodes, _ = stats[::2]
        if (not 0 < size < 524288 or not 0 < tokens < OLD_LIMIT
                or not 0 < nodes < OLD_AST_LIMIT):
            raise ValueError(f"fixture did not isolate the old function boundary: {stats}")
        suffix = ".exe" if target == "windows-x86_64" else ""
        diagnostic = f"too many functions (limit {OLD_FUNCTION_LIMIT})".encode("ascii")
        for mode, opts in enumerate(((), ("--opt", "--no-inline", "--stack=32MiB"))):
            argv = (name, flag, *opts)
            old = run(previous, *argv, status=None)
            if old.returncode != 1 or old.stdout or diagnostic not in old.stderr:
                raise ValueError(f"old function stage did not report its specific limit: "
                                 f"exit={old.returncode}, {old.stderr[-1000:]!r}")
            assembly = work / "functions.s"
            assembly.write_bytes(run(dynamic, *argv).stdout)
            probe = work / (f"functions-{mode}" + suffix)
            probe.write_bytes(run(assembler, assembly.name, flag).stdout)
            probe.chmod(0o700)
            if run(probe, status=42).stdout:
                raise ValueError("function-boundary executable produced unexpected output")
        print(f"Bootstrap function boundary: {count + 1} reachable functions, {nodes} nodes, "
              f"{tokens} tokens, {size} bytes; old anchor rejected, new anchor compiled "
              "and ran both default and optimized programs", flush=True)


if __name__ == "__main__":
    target, old, new, assembler, *function_tools = sys.argv[1:]
    root = Path(__file__).resolve().parents[1]
    verify(root, target, *(Path(path).resolve() for path in (old, new, assembler)))
    if function_tools:
        verify_functions(root, target, *(Path(path).resolve() for path in function_tools))
