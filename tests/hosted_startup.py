"""Native hosted startup prototype; no C host source or real service involved."""
import os
import platform
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = r"""
import "std:args";
import "std:io";
include "ENV_INCLUDE";

fn echo(bytes: scoped []u8) i64 {
    if (io::write_all(io::STDOUT, bytes) < 0) { return -1; }
    return len(bytes);
}

export "C" fn hosted_entry() i32 {
    let n = args::count();
    if (n == 4) {
        // Raw exec is confined to the fixture, which passes the entry envp
        // unchanged to an actual child image with no intervening shell.
        unsafe {
            let name = args::get(3);
            let av = alloc(16);
            put64(av, ptr(name));
            put64(av + 8, 0);
            sys_execve(name, av, __zcr_hosted_envp());
        }
        return 21;
    }
    if (n != 3) { return 2; }
    if (echo(argv_view(1)) != 0) { return 3; }
    if (echo(argv_view(2)) != 7) { return 4; }

    var small: [2]u8 = [65, 66];
    if (hosted_env_lookup_into(str_view("KEY"), view_mut(small)) != -34) { return 5; }
    if (small[0] != 65 || small[1] != 66) { return 6; }
    if (hosted_env_lookup_into(str_view("KEY_MISSING"), view_mut(small)) != -2) { return 7; }
    if (hosted_env_lookup_into(str_view("KEY_EMPTY"), view_mut(small)) != 0) { return 8; }
    if (hosted_env_lookup_into(str_view(""), view_mut(small)) != -22) { return 9; }
    if (hosted_env_lookup_into(str_view("KEY="), view_mut(small)) != -22) { return 10; }
    if (small[0] != 65 || small[1] != 66) { return 11; }

    var exact: [9]u8 = [];
    if (hosted_env_lookup_into(str_view("KEY"), view_mut(exact)) != 9) { return 12; }
    if (echo(view_mut(exact)) != 9) { return 13; }
    return 42;
}
"""
ENV = {"KEY_PREFIX": "decoy", "KEY_EMPTY": "", "KEY": "\u8bcd😀=a"}


def main(compiler):
    system = (sys.platform, platform.machine())
    if system == ("linux", "x86_64"):
        target, mode, link = "linux-x86_64", "elf-asm", ["-no-pie"]
    elif system == ("darwin", "arm64"):
        target, mode, link = "macos-aarch64", "asm", []
    else:
        raise SystemExit(f"unsupported hosted startup test host: {system}")
    with tempfile.TemporaryDirectory(prefix="zincar-hosted-startup-") as tmp:
        base = Path(tmp)
        src, asm, app = (base / name for name in ("entry.zcr", "entry.s", "app"))
        src.write_text(SOURCE.replace("ENV_INCLUDE", (ROOT / "lib/host_env.zcr").as_posix()), encoding="utf-8")
        command = [compiler, src, "--target=" + target, "--emit=" + mode,
                   "--safe", "--stdlib-root=" + str(ROOT / "lib")]
        for flags in ([], ["--opt"]):
            with asm.open("wb") as out:
                subprocess.run([*command, "--c-entry", *flags], stdout=out, check=True)
            subprocess.run([os.getenv("CC", "cc"), *link, asm, "-o", app], check=True)
            result = subprocess.run([app, "", "\u8bcd😀"], env=ENV, capture_output=True, timeout=10)
            assert (result.returncode, result.stdout, result.stderr) == (
                42, "\u8bcd😀\u8bcd😀=a".encode(), b""), result
            assert subprocess.run([app], env=ENV, timeout=10).returncode == 2
            child = subprocess.run([app, "a", "", "/usr/bin/env"], env=ENV,
                                   capture_output=True, timeout=10)
            expected = {f"{k}={v}".encode() for k, v in ENV.items()}
            assert (child.returncode, set(child.stdout.splitlines()), child.stderr) == (
                0, expected, b""), child

        def reject(text, option, message):
            src.write_text(text, encoding="utf-8")
            result = subprocess.run([*command, option], capture_output=True, timeout=10)
            assert result.returncode and not result.stdout and message in result.stderr, result

        reject('export "C" fn hosted_entry() i32 { let x = __zcr_hosted_envp(); return 0; }',
               "--c-entry", b"unsafe context")
        reject('export "C" fn hosted_entry() i32 { unsafe { let x = __zcr_hosted_envp(); } return 0; }',
               "--c-abi", b"hosted environment requires --c-entry")
        reject('import "std:args";\nexport "C" fn hosted_entry() i32 { if (args::count() == 0) { return 1; } return 0; }',
               "--c-abi", b"trusted startup arguments")
        reject('export "C" fn hosted_entry(i: i32) i32 { return i; }',
               "--c-entry", b"--c-entry requires export C")
    print(f"{target}: hosted startup arguments, environment typing and native exec inheritance PASS")


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(strict=True))
