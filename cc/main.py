#!/usr/bin/env python3
"""zincarc — the driver.

    .zcr ──front──▶ IR ──back──▶ .cas ──asm0(subprocess)──▶ ELF

The three layers are independent; the driver is the only place that sees them all (see the driver layer of layers.toml).
Note that the last step is a **subprocess** rather than an import: the assembler is a leaf layer and must be
replaceable wholesale — once the driver imports its internals, that "replaceable wholesale" becomes empty talk.
"""

from __future__ import annotations

import platform
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from cc.back.x86_64 import (
    TARGETS as X86_TARGETS, BackendError, compile_module as compile_x86,
)
from cc.back.aarch64 import (
    TARGETS as AARCH64_TARGETS, BackendError as ArmBackendError,
    compile_module as compile_arm64,
)
from cc.back.linux_aarch64 import TARGET as LINUX_AARCH64, compile_module as compile_linux_aarch64
from cc.back.windows_aarch64 import TARGET as WINDOWS_ARM_TARGET, compile_module as compile_windows_arm64
from cc.windows_aarch64_link import link as link_windows_arm64
from limits.limits import apply_recursion_limit
from cc.front.codegen import GenError, compile_source
from cc.front.lexer import LexError
from cc.front.loader import IncludeError, load
from cc.front.parser import ParseError
from ir.model import IRParseError, to_text

ASM = ROOT / "asm0" / "zincaras.py"

TARGETS = X86_TARGETS + AARCH64_TARGETS + (LINUX_AARCH64, WINDOWS_ARM_TARGET,)


def host_target() -> str | None:
    """The target the current host can execute natively; None if it cannot be detected, which then demands an explicit --target."""
    system = platform.system()
    machine = platform.machine().lower()
    if system == "Linux" and machine in ("x86_64", "amd64"):
        return "linux-x86_64"
    if system == "Linux" and machine in ("aarch64", "arm64") and sys.maxsize > 2**32:
        return LINUX_AARCH64
    if system == "Darwin" and machine == "arm64":
        return "macos-aarch64"
    if system == "Darwin" and machine == "x86_64":
        return "macos-x86_64"
    if system == "Windows" and machine in ("arm64", "aarch64"):
        return WINDOWS_ARM_TARGET
    return None

USAGE = """Usage: zincarc <file.zcr> [options]

  --emit=ir      emit only IR text
  --emit=asm     emit assembly text (.cas / .s)
  --emit=exe     emit an executable file (default)
  --target=T     target platform (default: detect host: linux-x86_64 / linux-aarch64 / macos-x86_64 / macos-aarch64 / windows-aarch64)
  -o PATH        output path (default: IR/assembly to stdout, exe uses source file name)
"""


_LAYER = {LexError: "lexical", ParseError: "Syntax", GenError: "semantics"}


def fail(path: Path, e: Exception, src=None) -> int:
    """Print a diagnostic.

    src is a loader.Source (the expanded source plus the line map). The line numbers the lexer and the parser
    see are the **expanded** ones, and include splices in dozens or hundreds of lines up front — without the map,
    an error on line 4 gets reported on line 165.

    The format is byte-identical to the zincar side: `<file>:<line>[:<col>]: <layer> error: <message>`. The layer
    prefix is not decoration — it tells the user which layer to look in, and tests/codegen.sh and
    tests/driver.sh now compare diagnostics byte for byte, so a single word of difference turns them red.
    """
    if isinstance(e, IncludeError):
        # IncludeError carries the original file coordinates; no lookup needed
        print(f"{e.path}:{e.line}: error: {e.msg}", file=sys.stderr)
        return 1

    layer = _LAYER.get(type(e))
    if layer is None:
        print(f"{path}: error: {e}", file=sys.stderr)
        return 1

    col = getattr(e, "col", 0)
    if src is not None:
        f, l, c = src.where(e.line, col)
        where = f"{f}:{l}:{c}" if col else f"{f}:{l}"
    else:
        where = f"{path}:{e.line}:{col}" if col else f"{path}:{e.line}"
    print(f"{where}: {layer} error: {e.msg}", file=sys.stderr)
    return 1


ASM_ARM = ROOT / "asm0" / "arm64asm.py"


def link_arm64(asm_text: str, out: Path) -> None:
    """The macos-aarch64 output path: use zincar's own AArch64 assembler.

    The product is a dynamic Mach-O (LC_MAIN + dyld + empty dyld metadata + an ad-hoc signature). A static
    LC_UNIXTHREAD on native arm64 gets SIGKILLed outright by the macOS 27 ASP, so this path no longer uses the
    x86 static wrapper.
    """
    with tempfile.TemporaryDirectory(prefix="zincar-") as tmp:
        src = Path(tmp) / "unit.s"
        src.write_text(asm_text, encoding="utf-8")
        out.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [sys.executable, str(ASM_ARM), str(src), "-o", str(out)],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError("AArch64 assembly failed: " +
                               (proc.stderr.strip() or proc.stdout.strip()))
    out.chmod(0o755)


def link(cas_text: str, out: Path, target: str) -> None:
    """Call the assembler to turn .cas into an ELF/Mach-O, then set the executable bit."""
    if target == WINDOWS_ARM_TARGET:
        link_windows_arm64(cas_text, out)
        return
    if target in AARCH64_TARGETS:
        link_arm64(cas_text, out)
        return
    if target == LINUX_AARCH64:
        with tempfile.TemporaryDirectory(prefix="zincar-") as tmp:
            src = Path(tmp) / "unit.s"
            src.write_text(cas_text, encoding="utf-8")
            out.parent.mkdir(parents=True, exist_ok=True)
            proc = subprocess.run(
                [sys.executable, str(ROOT / "asm0" / "linux_aarch64.py"), str(src), "-o", str(out)],
                capture_output=True, text=True,
            )
        if proc.returncode != 0:
            raise RuntimeError("Linux AArch64 assembly failed: " + (proc.stderr.strip() or proc.stdout.strip()))
        return
    with tempfile.TemporaryDirectory(prefix="zincar-") as tmp:
        cas = Path(tmp) / "unit.cas"
        cas.write_text(cas_text, encoding="utf-8")
        out.parent.mkdir(parents=True, exist_ok=True)
        proc = subprocess.run(
            [sys.executable, str(ASM), str(cas), "-o", str(out),
             f"--target={target}"],
            capture_output=True, text=True,
        )
        if proc.returncode != 0:
            raise RuntimeError("Assembly failed: " + (proc.stderr.strip() or proc.stdout.strip()))
    out.chmod(0o755)


def main(argv: list[str]) -> int:
    apply_recursion_limit()   # reachable depth is decided by AST_MAX; the default 1000 frames are not enough
    emit = "exe"
    tgt = host_target()
    out: Path | None = None
    srcs: list[str] = []

    i = 1
    while i < len(argv):
        a = argv[i]
        if a.startswith("--emit="):
            emit = a.split("=", 1)[1]
            if emit not in ("ir", "asm", "exe"):
                print(f"unknown --emit={emit} (one of ir / asm / exe)", file=sys.stderr)
                return 2
            i += 1
        elif a.startswith("--target="):
            # The target is now an explicit input, no longer "wherever the compiler happens to run". Once the
            # second target appears it stops being merely validated and is really passed down: the backend's
            # sys_num / mmap_flags and the assembler's wrappers all branch on it.
            tgt = a.split("=", 1)[1]
            if tgt not in TARGETS:
                print(f"Unknown --target={tgt} (available: {' / '.join(TARGETS)})",
                      file=sys.stderr)
                return 2
            i += 1
        elif a in ("-o", "--output"):
            if i + 1 >= len(argv):
                print("-o requires a path", file=sys.stderr)
                return 2
            out = Path(argv[i + 1])
            i += 2
        elif a in ("-h", "--help"):
            print(USAGE, end="")
            return 0
        elif a.startswith("-"):
            print(f"Unknown option {a}\n\n{USAGE}", end="", file=sys.stderr)
            return 2
        else:
            srcs.append(a)
            i += 1

    if len(srcs) != 1:
        print(USAGE, end="", file=sys.stderr)
        return 2
    if tgt is None:
        print("Cannot detect --target from the host; please specify it explicitly "
              + " / ".join(TARGETS), file=sys.stderr)
        return 2

    src_path = Path(srcs[0])
    try:
        src = load(src_path)
    except IncludeError as e:
        # It failed during loading; there is no Source to look things up in
        return fail(src_path, e)
    except OSError:
        # Same rule as on the zincar side: the position is the start of the file, without a column (there is no
        # line to blame). Exit code 1, not 2: "cannot read the file" means "this compilation failed".
        print(f"{src_path}:1: Error: cannot read file", file=sys.stderr)
        return 1

    # Frontend: source → IR
    try:
        mod = compile_source(src)
    except (LexError, ParseError, GenError) as e:
        return fail(src_path, e, src)

    if emit == "ir":
        text = to_text(mod)
        if out:
            out.write_text(text, encoding="utf-8")
        else:
            sys.stdout.write(text)
        return 0

    # Backend: IR → assembly text
    try:
        if tgt == LINUX_AARCH64:
            asm_text = compile_linux_aarch64(mod)
        elif tgt == WINDOWS_ARM_TARGET:
            asm_text = compile_windows_arm64(mod)
        elif tgt in AARCH64_TARGETS:
            asm_text = compile_arm64(mod, tgt)
        else:
            asm_text = compile_x86(mod, tgt)
    except (BackendError, ArmBackendError, IRParseError) as e:
        return fail(src_path, e, src)

    if emit == "asm":
        if out:
            out.write_text(asm_text, encoding="utf-8")
        else:
            sys.stdout.write(asm_text)
        return 0

    # Link: assembly text → ELF / Mach-O
    try:
        if out is not None and str(out) == "-":
            with tempfile.TemporaryDirectory(prefix="zincar-out-") as tmp:
                target = Path(tmp) / (src_path.stem or "a.out")
                link(asm_text, target, tgt)
                sys.stdout.buffer.write(target.read_bytes())
        else:
            target = out or Path(src_path.stem + (".exe" if tgt == WINDOWS_ARM_TARGET else ""))
            link(asm_text, target, tgt)
    except RuntimeError as e:
        print(f"{src_path}: {e}", file=sys.stderr)
        return 1
    return 0


def main_on_big_stack() -> int:
    """Run main() on a thread with a 64 MiB stack.

    CPython < 3.11 evaluates Python-to-Python calls on the C stack, and macOS fixes the main
    thread's stack at 8 MiB; S9 parses expressions 40000 levels deep (AST_MAX is 65536), which
    overflows it and SIGSEGVs. A dedicated thread is guaranteed the stack size asked for below.
    3.11+ keeps Python frames off the C stack and calls main() directly, so this path is only
    for the floor.
    """
    import threading

    try:
        threading.stack_size(64 << 20)
    except (ValueError, RuntimeError):
        return main(sys.argv)
    rc = [1]

    def target() -> None:
        try:
            rc[0] = main(sys.argv)
        except SystemExit as e:
            rc[0] = e.code if isinstance(e.code, int) else (0 if e.code is None else 1)

    try:
        t = threading.Thread(target=target, name="zincar")
        t.start()
    except RuntimeError:
        return main(sys.argv)
    t.join()
    return rc[0]


if __name__ == "__main__":
    if sys.version_info < (3, 11):
        sys.exit(main_on_big_stack())
    sys.exit(main(sys.argv))
