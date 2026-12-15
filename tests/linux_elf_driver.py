"""Verify the native build driver's shared Linux, macOS ARM64 and Windows x64 text paths."""
import argparse
import json
import pathlib
import platform
import subprocess
import sys
import tempfile


def run(argv, cwd, expected=0):
    res = subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    assert res.returncode == expected, (argv, res.returncode, res.stdout, res.stderr)
    return res


def logged_tool(work, kind, binary):
    script = work / kind
    script.write_text(f"""#!{sys.executable}
import json, os, sys
with open({str(work / (kind + ".log"))!r}, "a") as f:
    f.write(json.dumps(sys.argv[1:]) + "\\n")
os.execv({binary!r}, [{binary!r}] + sys.argv[1:])
""", encoding="utf-8")
    script.chmod(0o755)
    return str(script)


def check(driver, compiler, assembler):
    linux = platform.system() == "Linux" and platform.machine() == "x86_64"
    mac = platform.system() == "Darwin" and platform.machine() == "arm64"
    hosts = ["linux-x86_64", "macos-aarch64", "windows-x86_64", "macos-x86_64"]
    modes = {hosts[0]: "--emit=elf-asm", hosts[1]: "--emit=asm", hosts[2]: "--emit=coff-asm"}
    with tempfile.TemporaryDirectory(prefix="zincar-shared-driver-") as d:
        work = pathlib.Path(d)
        (work / "compute.zcr").write_text("fn main() i64 { return 42; }\n", encoding="ascii")
        (work / "bad.zcr").write_text("fn main() i64 { return missing; }\n", encoding="ascii")
        cc = logged_tool(work, "cc", compiler)
        az = logged_tool(work, "az", assembler)
        dist = [
            ("linux-base", hosts[0], []),
            ("linux-opt", hosts[0], ["--opt"]),
            ("linux-auto", hosts[0], ["--stack=auto"]),
            ("linux-guard", hosts[0], ["--opt", "--safe", "--stack-guard", "--stack=auto"]),
            ("mac-arm-base", hosts[1], []),
            ("mac-arm-opt", hosts[1], ["--opt"]),
            ("mac-arm-guard", hosts[1], ["--opt", "--safe", "--stack-guard", "--stack=auto"]),
            ("mac-intel-cas", hosts[3], []),
            ("windows-coff", hosts[2], []),
            ("windows-coff-guard", hosts[2], ["--opt", "--safe", "--stack-guard", "--stack=3MiB"]),
        ]
        for outname, target, flags in dist:
            shared = target in modes
            out = work / outname
            args = [driver, cc, az, target]
            tf = "--target=" + target
            run(args + ["compute.zcr", outname, *flags], work)
            cc_log = json.loads((work / "cc.log").read_text().splitlines()[-1])
            as_log = json.loads((work / "az.log").read_text().splitlines()[-1])
            assert cc_log == ["compute.zcr", tf] + (
                [modes[target]] if shared else []
            ) + flags, cc_log
            assert as_log[0].endswith(".s" if shared else ".cas") and as_log[1:] == [tf], as_log
            assert not list(work.glob(outname + ".mkexe.*")), "temporary files leaked"

            legacy = run([compiler, "compute.zcr", tf, *flags], work).stdout
            (work / "comparison.cas").write_bytes(legacy)
            assert out.read_bytes() == run([assembler, "comparison.cas", tf], work).stdout
            if (linux and target == hosts[0]) or (mac and target == hosts[1]):
                payload = run([str(out)], work, expected=42)
                assert not payload.stdout and not payload.stderr
            saved = out.read_bytes()
            stamp = (work / (outname + ".mkexe")).read_bytes()
            assert stamp[0] == (4 if shared else 3)
            assert b"is up to date" in run(args + ["compute.zcr", outname, *flags], work).stdout
            if target in (hosts[1], hosts[2]):
                # A pre-migration artifact must rebuild once, even
                # when its source and compiler/assembler have not changed.
                stamp_path = work / (outname + ".mkexe")
                stamp_path.write_bytes(bytes([3]) + stamp[1:])
                updated = run(args + ["compute.zcr", outname, *flags], work)
                assert b"is up to date" not in updated.stdout
                stamp = stamp_path.read_bytes()
                assert stamp[0] == 4 and out.read_bytes() == saved
            failed = run(args + ["bad.zcr", outname, *flags], work, expected=1)
            assert b"undefined variable missing" in failed.stderr
            assert out.read_bytes() == saved and (work / (outname + ".mkexe")).read_bytes() == stamp
            assert not list(work.glob(outname + ".mkexe.*")), "temporary files leaked on failure"
            print("native driver: " + outname + " parity + cache + error preservation")
        if not linux:
            print("ELF execution omitted: host is not Linux x86-64")
        if not mac:
            print("Mach-O ARM64 execution omitted: host is not macOS ARM64")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    real = lambda v: str(pathlib.Path(v).resolve())
    p.add_argument("driver", type=real)
    p.add_argument("compiler", type=real)
    p.add_argument("assembler", type=real)
    a = p.parse_args()
    check(a.driver, a.compiler, a.assembler)
