#!/usr/bin/env python3
"""Native Intel source-install and no-filesystem-write JIT acceptance."""
import argparse
import json
import os
from pathlib import Path
import platform
import struct
import runpy
import subprocess
import sys
import tempfile
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--installed-root", type=Path,
                        help="reuse a disposable, source-installed Intel checkout")
    parser.add_argument("--rosetta-smoke", action="store_true",
                        help="explicit local preflight; never reports native Intel acceptance")
    args = parser.parse_args()
    intel = runpy.run_path(str(ROOT / "tests/macho_intel_gate.py"))
    native = intel["native_intel"]()
    if not native and not (args.rosetta_smoke and
                           (platform.system(), platform.machine()) == ("Darwin", "x86_64")):
        parser.exit(2, "requires native Intel macOS (Rosetta is only an explicit smoke mode)\n")

    shared = runpy.run_path(str(ROOT / "tests/jit.py"))
    run, must, snap = shared["run"], shared["must"], shared["snapshot_tree"]
    with tempfile.TemporaryDirectory(prefix="zincar-intel-jit-") as temp:
        work = Path(temp)
        scripts = work / "script dir !"
        scripts.mkdir()
        probe = scripts / "program ü.zcr"
        (scripts / "helper.zcr").write_text(
            "var n: i64 = 40;\nvar bss: i64 = 0;\n"
            "fn value() i64 { n = n + 1; bss = bss + 1; return n + bss; }\n",
            encoding="utf-8")
        probe.write_text('include "helper.zcr";\nimport "std:io";\n'
                         'fn main() i64 { io::write_line(1, "installed"); return value(); }\n',
                         encoding="utf-8")
        if args.installed_root:
            installed = args.installed_root.resolve()
        else:
            source = shared["stage_checkout"](work / "fresh source !")
            missing = run([sys.executable, str(source / "bin/zincar"), "run", probe.name],
                          cwd=scripts)
            must(missing.returncode == 1 and b"tools are missing" in missing.stderr,
                 "uninstalled script should be rejected, not built", missing)
            must(not (source / ".build").exists(), "uninstalled script wrote a cache")
            install = run([sys.executable, "-I", "-B", "tools/bootstrap.py", "--install"],
                          cwd=source, timeout=420)
            must(install.returncode == 0, "Intel source installation failed", install)
            installed = source.rename(work / "relocated source !")
        cli = installed / "bin/zincar"
        manifest = installed / ".build/jit-tools.macos-x86_64.json"
        saved = manifest.read_bytes()
        metadata = json.loads(saved)
        must(metadata["target"] == "macos-x86_64", "not an Intel install")
        shim = work / "Python only"
        shim.mkdir()
        (shim / "python3").symlink_to(sys.executable)
        env = dict(os.environ, PATH=str(shim))
        before = (snap(work), snap(installed))
        blocked = run(["/usr/bin/sandbox-exec", "-p", "(version 1)(allow default)(deny file-write*)",
                       str(cli), "run", "--safe", "--opt", probe.name, "--"],
                      cwd=scripts, env=env)
        must((blocked.returncode, blocked.stdout, blocked.stderr) == (42, b"installed\n", b""),
             "Intel JIT first run with filesystem writes denied failed", blocked)
        must((snap(work), snap(installed)) == before, "Intel JIT wrote files")
        bss = work / "all-zero globals.zcr"
        bss.write_text("var g: i64 = 0;\nfn main() i64 { g = 42; return g; }\n",
                       encoding="utf-8")
        empty_data = run([cli, "run", bss], cwd=scripts, env=env)
        must((empty_data.returncode, empty_data.stdout, empty_data.stderr) == (42, b"", b""),
             "Intel JIT did not map zero-fill globals", empty_data)

        # Defensive parser checks against mutations of real assembler output.
        c1 = installed / ".build/zincar1.macos"
        assembler = installed / ".build/zincar-as.macos"
        runner = installed / ".build/jit_runner.macos-x86_64"
        target = "--target=macos-x86_64"
        assembly = run([c1, bss, target, "--emit=macho-intel-asm"], cwd=scripts)
        must(assembly.returncode == 0, "could not emit Intel validation fixture", assembly)
        image = run([assembler, "--stdin", target], input_bytes=assembly.stdout, cwd=scripts)
        must(image.returncode == 0, "could not assemble Intel validation fixture", image)
        for offset, invalid in ((4, 0x0100000C), (32 + 72 + 60, 7)):
            blob = bytearray(image.stdout)
            struct.pack_into("<I", blob, offset, invalid)
            fd, sink = os.pipe()
            with os.fdopen(sink, "wb") as pipe:
                try:
                    child = subprocess.Popen([runner, str(fd), str(len(blob)), str(bss)],
                                              pass_fds=(fd,), stdout=subprocess.PIPE,
                                              stderr=subprocess.PIPE)
                finally:
                    os.close(fd)
                pipe.write(blob)
            out, err = child.communicate(timeout=10)
            must(child.returncode == 1 and not out and b"invalid compiler image" in err,
                 "Intel runner accepted malformed CPU or RWX header", (offset, out, err))

        # A normal caller can still request file I/O in the script itself.
        writer = work / "writer.zcr"
        writer.write_text(shared["WRITE_SCRIPT"], encoding="utf-8")
        output = work / "user output"
        wrote = run([cli, "run", writer, "--", str(output)], cwd=scripts, env=env)
        must(wrote.returncode == 7 and output.read_bytes() == b"hello file\n",
             "Intel JIT denied script-owned I/O", wrote)

        metadata["target"] = "macos-aarch64"
        manifest.write_text(json.dumps(metadata), encoding="utf-8")
        try:
            stale_before = (snap(work), snap(installed))
            stale = run([cli, "run", probe.name], cwd=scripts, env=env)
            must(stale.returncode == 1 and b"version mismatch" in stale.stderr,
                 "Intel JIT accepted a foreign manifest", stale)
            must((snap(work), snap(installed)) == stale_before, "failed run repaired the install")
        finally:
            manifest.write_bytes(saved)
        for option in ("--target=macos-aarch64", "--backend=llvm", "--stack=auto", "--stack-guard"):
            denied = run([cli, "run", option, probe.name], cwd=scripts, env=env)
            must(denied.returncode == 2 and b"JIT" in denied.stderr,
                 "unsupported option did not fail clearly", denied)

        # Reuse the exact same frontend/CLI contract used by macOS arm64
        # and Linux: high-bit bytes, empty/unicode arguments, faults, Ctrl-C.
        with patch.dict(os.environ, {"PATH": str(shim) + ":/usr/bin:/bin"}):
            for name in ("test_safe_option", "test_arguments_and_binary_stdio",
                         "test_compile_error_crash_ctrl_c"):
                shared[name](work, installed)
    label = "INSTALLED MACOS INTEL JIT PASS" if native else "ROSETTA JIT SMOKE PASS (NOT NATIVE INTEL)"
    print(label)


if __name__ == "__main__":
    main()
