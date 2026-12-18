"""Link standard ARM64 COFF assembly with opt-in clang/lld-link; no Windows SDK."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from limits.limits import STACK_BYTES


IMPORTS = {
    "KERNEL32": (
        "ExitProcess", "GetCommandLineW", "VirtualAlloc", "VirtualFree", "LocalFree",
        "WideCharToMultiByte", "MultiByteToWideChar", "GetLastError",
        "GetStdHandle", "ReadFile", "WriteFile", "CreateFileW", "CloseHandle", "Sleep",
        "GetFileAttributesExW", "DeleteFileW",
    ),
    "SHELL32": ("CommandLineToArgvW",),
}


def tool(setting, name):
    path = shutil.which(os.environ.get(setting, name))
    if path is None:
        raise RuntimeError(f"windows-aarch64 requires {name} on PATH (or set {setting})")
    return os.path.abspath(path)


def execute(args, cwd):
    try:
        proc = subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
    except OSError as exc:
        raise RuntimeError(f"cannot execute {Path(args[0]).name}: {exc}") from exc
    if proc.returncode:
        raise RuntimeError(f"Windows ARM64 {Path(args[0]).name} failed: " +
                           (proc.stderr.strip() or proc.stdout.strip()))


def link(asm, out, stack=STACK_BYTES * 2):
    clang = tool("ZINCAR_WINDOWS_ARM64_CLANG", "clang")
    lld = tool("ZINCAR_WINDOWS_ARM64_LLD", "lld-link")
    with tempfile.TemporaryDirectory(prefix="zincar-winarm-") as tmp:
        workspace = Path(tmp)
        (workspace / "unit.s").write_text(asm, encoding="utf-8")
        execute([clang, "--target=aarch64-pc-windows-msvc", "-c", "unit.s", "-o", "unit.obj"], tmp)
        libs = []
        for library, names in IMPORTS.items():
            definition = library + ".def"
            lib = library + ".lib"
            (workspace / definition).write_text(
                f"LIBRARY {library}.dll\nEXPORTS\n" + "\n".join(names) + "\n", encoding="ascii")
            execute([lld, "/lib", "/machine:arm64", "/def:" + definition, "/out:" + lib], tmp)
            libs.append(lib)
        execute([lld, "/machine:arm64", "/entry:zcr_windows_start", "/subsystem:console",
                 "/nodefaultlib", "/Brepro", f"/stack:{stack},65536",
                 "/out:unit.exe", "unit.obj", *libs], tmp)
        out.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(workspace / "unit.exe", out)
