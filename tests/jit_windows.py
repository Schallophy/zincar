"""Actual Windows x64 installed JIT acceptance (called by windows_install.py)."""
import hashlib
import os
from pathlib import Path
import runpy
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]


def snapshot(root):
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).digest()
        for path in root.rglob("*") if path.is_file()
    }


def exercise(root, generation, env):
    contract = runpy.run_path(str(ROOT / "tests/jit_contract.py"))
    # The previous default no-JIT route is never used here. PATH has only
    # System32 and the working directory is not the installation directory.
    cmd = str(Path(os.environ["SystemRoot"]) / "System32/cmd.exe")
    cli = root / "bin/zincar.cmd"
    runner = generation / "zincar-jit.exe"
    direct = [runner, generation / "zincar1.exe", generation / "zincar-as.exe", root / "lib", "run"]
    with tempfile.TemporaryDirectory(prefix="Zincar JIT script ! ") as tmp:
        work = Path(tmp)
        scripts = {
            "args.zcr": contract["ARGS_SCRIPT"],
            "filter.zcr": contract["FILTER_SCRIPT"],
            "write.zcr": runpy.run_path(str(ROOT / "tests/jit.py"))["WRITE_SCRIPT"],
            "logic.zcr": ("fn fib(n:i64) i64 { if (n < 2) { return n; } "
                          "return fib(n-1) + fib(n-2); }\n"
                          "fn main() i64 { if (fib(9) != 34) { return 9; } return 42; }\n"),
            "legacy-raw.zcr": "fn main() i64 { let storage = alloc(8); return 42; }\n",
            "bad.zcr": "fn main() i64 { return missing; }\n",
            "crash.zcr": "fn main() i64 { var p = 0; unsafe { return get64(p); } }\n",
        }
        for file, content in scripts.items():
            (work / file).write_text(content, encoding="utf-8")
        clean_env = dict(env, TMP=str(work / "nonexistent"), TEMP=str(work / "nonexistent"))

        def run_public(*args, data=b"", allow_temp=False):
            # Use CMD explicitly, quoting the launcher and shell-sensitive
            # tokens. %* is passed as-is, not rebuilt using batch 'shift'.
            quoted = " ".join('"' + str(x) + '"' for x in (cli, "run", *args))
            line = f'"{cmd}" /d /v:off /s /c "{quoted}"'
            return subprocess.run(line, executable=cmd, cwd=work,
                                  env=env if allow_temp else clean_env,
                                  input=data, capture_output=True, timeout=50)

        def require(p, code, out):
            assert (p.returncode, p.stdout, p.stderr) == (code, out, b""), p

        # Run the same native argument/stdin contract as the other hosts.
        # Direct runner launch preserves arbitrary Win32 argv (embedded
        # quotes); the public CMD entry additionally checks shell quoting.
        def run_contract(source, *args, input_bytes=None, native=False):
            return subprocess.run([*direct, *(("--native",) if native else ()),
                                   source, "--", *args], cwd=work,
                                  env=env if native else clean_env, input=input_bytes,
                                  capture_output=True, timeout=50)

        contract_work = work / "shared contract"
        contract_work.mkdir()
        contract["exercise"](contract_work, run_contract,
                             run_native=lambda *a, **kw: run_contract(*a, **kw, native=True),
                             cache_snapshot=lambda: snapshot(root))
        before = (snapshot(root), snapshot(work))
        require(run_public("--safe", "--opt", "logic.zcr"), 42, b"")
        require(run_public("args.zcr", "--", "with space", "", "--flag",
                           "unicodé", "amp&bang!", "--raw", "--safe"), 42,
                b"with space\n\n--flag\nunicod\xc3\xa9\namp&bang!\n--raw\n--safe\n")
        # Direct launcher path tests exact Win32 argv round trips, including
        # embedded literal quotes/trailing slashes outside CMD syntax.
        require(subprocess.run([*direct, "args.zcr", "--", 'quote"x', "tail\\", "-"],
                               cwd=work, env=clean_env, input=b"", capture_output=True, timeout=50),
                42, b'quote"x\ntail\\\n-\n')
        for payload in (b"", b"first\r\nsecond", bytes(range(256)) * 20):
            require(run_public("filter.zcr", data=payload), 0, payload)
        bad = run_public("bad.zcr")
        assert bad.returncode == 1 and b"undefined variable missing" in bad.stderr, bad
        crash = run_public("crash.zcr")
        assert crash.returncode == 139, crash
        require(run_public("logic.zcr"), 42, b"")
        for native in ((), ("--native",)):
            allow_temp = bool(native)
            for opt in ((), ("--opt",)):
                require(run_public(*native, *opt, "--raw", "legacy-raw.zcr",
                                   allow_temp=allow_temp), 42, b"")
                for mode in ((), ("--safe",)):
                    checked = run_public(*native, *opt, *mode, "legacy-raw.zcr",
                                         allow_temp=allow_temp)
                    assert checked.returncode == 1 and b"requires an unsafe context" in checked.stderr, checked
            for mode in (("--safe", "--raw"), ("--raw", "--safe")):
                conflict = run_public(*native, *mode, "legacy-raw.zcr", allow_temp=allow_temp)
                assert conflict.returncode == 2 and b"mutually exclusive" in conflict.stderr, conflict
        assert before == (snapshot(root), snapshot(work)), "JIT modified installed files or workdir"
        require(run_public("write.zcr", "--", "allowed script file.txt"), 7, b"")
        assert (work / "allowed script file.txt").read_bytes() == b"hello file\n"
        require(run_public("--native", "logic.zcr", allow_temp=True), 42, b"")
    print("WINDOWS JIT PASS: installed argv/stdio, native RX execution, faults, no toolchain output files")
