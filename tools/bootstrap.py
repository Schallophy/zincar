#!/usr/bin/env python3
# tools/bootstrap.py — the developer entry for the Python → seed → zincar chain.
#
# POSIX runs tests/bootstrap.zcr; Windows x64 uses tools/windows_cold.py.
# The Windows --install path verifies the full source chain before publication.
#
# Usage:
#   tools/bootstrap.py                 # artifacts in .build/bootstrap/<host>/
#   tools/bootstrap.py --cold          # source-only verification in a disposable tree
#   tools/bootstrap.py --install       # also write the bin/zincar cache in .build/
#   BOOTSTRAP_DIR=/tmp/x tools/bootstrap.py
#
# Python >= 3.9; zincarc also honours PY, so pick it here and pass it in.

import hashlib
import os
import platform
from pathlib import Path
import runpy
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def host_target():
    system = platform.system()
    machine = platform.machine()
    if system == "Windows" and machine.lower() in ("amd64", "x86_64") and sys.maxsize > 2**32:
        return "windows-x86_64"
    if system == "Linux" and machine == "x86_64":
        return "linux-x86_64"
    if system == "Darwin" and machine == "arm64":
        return "macos-aarch64"
    if system == "Darwin" and machine == "x86_64":
        return "macos-x86_64"
    return ""


def python_for_seed():
    explicit = os.environ.get("PY")
    if explicit:
        return shutil.which(explicit) or explicit

    probe = "import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)"
    for cand in ("python3", "python3.14", "python3.13", "python3.12", "python3.11", "python3.10", "python3.9"):
        exe = shutil.which(cand)
        if not exe:
            continue
        try:
            if subprocess.run([exe, "-c", probe], stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0:
                return exe
        except OSError:
            pass
    return None


def source_inputs(root, windows=False):
    """Enumerate the exact source-only bootstrap staging inventory."""
    root = Path(root).resolve()
    files = [root / name for name in (
        "tools/tool_policy.py", "compiler/main.modules", "compiler/as.modules",
        "compiler/jitc.modules",
        "tools/jit_tools.py", "tools/jit_linux.py",
        "bin/zincar", "zincarc", "bootstrap.lock", "tools/bootstrap.py", "tools/capacity_gate.py",
        "tools/check-label-growth.sh",
        "tools/anchor_audit.py", "tools/bootstrap_anchors.json", "tools/bootstrap_seed.json", "tests/bootstrap_token_anchor.py",
        "tools/mkexe.zcr", "tools/sha256.zcr", "tools/stack_gate.py", "tools/frame_gate.py", "tools/guard_gate.py", "tests/bootstrap.zcr",
    )]
    for folder in ("asm0", "cc", "ir", "limits"):
        files.extend((root / folder).rglob("*.py"))
    # Windows stages its own runtime under seed/rt after the audit.
    files.extend((root / "seed").glob("*.zcr"))
    for folder in ("bootstrap", "compiler", "rt", "lib", "tests/lib", "examples"):
        files.extend((root / folder).rglob("*.zcr"))
    files.extend((root / "bootstrap").glob("*/PROVENANCE.md"))
    if windows:
        files.extend(root / name for name in (
            "tools/windows_cold.py", "tools/windows_bridge.cas", "tools/jit_windows.c", "bin/zincar.cmd",
            "tests/windows-native.cmd", "tests/windows_probe.zcr", "tests/windows_dir.zcr", "README.md",
            "tests/fixtures/large-pe.s",
        ))
    return files


def stage_sources(work, windows=False, source_root=None):
    """Copy the bootstrap inputs, never a cached tool, wheel, dylib or bytecode."""
    root = Path(source_root or ROOT).resolve()
    files = source_inputs(root, windows=windows)
    text_bytes = 0
    for src in files:
        rel = src.relative_to(root)
        if src.resolve() != src or not src.is_file():
            raise ValueError(f"expected regular source file: {rel}")
        data = src.read_bytes()
        if b"\0" in data:
            raise ValueError(f"binary input: {rel}")
        data.decode("utf-8")  # validate text, preserve exact bytes, including line endings
        text_bytes += len(data)
        dest = work / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    verify = runpy.run_path(str(Path(ROOT) / "tools/anchor_audit.py"))["verify"]
    verify(work.resolve())
    print(f"Cold bootstrap: {len(files)} text inputs, no cached tools", flush=True)
    print(f"Bootstrap input size: {text_bytes} bytes", file=sys.stderr, flush=True)


def audit_anchors():
    root = Path(ROOT).resolve()
    report = runpy.run_path(str(root / "tools/anchor_audit.py"))["report"]
    report(root, sys.stderr)


def publish_windows(cache, compiler, assembler, jit_runner=None):
    """Publish one complete tool generation by replacing one pointer atomically."""
    if not compiler or not assembler:
        raise ValueError("empty Windows toolchain")
    pair = {"zincar1.exe": compiler, "zincar-as.exe": assembler}
    if jit_runner is not None:
        if not jit_runner:
            raise ValueError("empty Windows JIT runner")
        pair["zincar-jit.exe"] = jit_runner
    key = hashlib.sha256(b"".join(hashlib.sha256(data).digest()
                                   for data in pair.values())).hexdigest()
    release = cache / key
    if release.resolve() != release:
        raise ValueError("expected a local Windows cache, not a redirected directory")
    cache.mkdir(parents=True, exist_ok=True)
    # Build on the same volume. Parallel installs of the same pair can race
    # on rename; a winning (or existing) directory must match every byte.
    with tempfile.TemporaryDirectory(prefix=".install-", dir=cache) as tmp:
        staged = Path(tmp) / "pair"
        staged.mkdir()
        for name, data in pair.items():
            (staged / name).write_bytes(data)
        if not release.exists():
            try:
                staged.rename(release)
            except OSError:
                if not release.is_dir():
                    raise
        for name, data in pair.items():
            tool = release / name
            if tool.resolve() != tool or tool.read_bytes() != data:
                raise ValueError(f"damaged Windows tool cache: {tool}")
    # Readers hold a single generation name for their entire invocation.
    # Keep old directories for in-flight builds even after a successful flip.
    marker = tempfile.NamedTemporaryFile(dir=cache, prefix=".current-", delete=False)
    try:
        with marker:
            marker.write((key + "\r\n").encode("ascii"))
        os.replace(marker.name, cache / "current")
    except BaseException:
        Path(marker.name).unlink(missing_ok=True)
        raise
    return release


def build_windows_jit(work):
    """Source installation only; the installed runner needs neither Clang nor Python."""
    clang = shutil.which("clang.exe")
    if clang is None and "ProgramFiles" in os.environ:
        candidate = Path(os.environ["ProgramFiles"]) / "LLVM/bin/clang.exe"
        if candidate.is_file():
            clang = str(candidate)
    if clang is None:
        raise RuntimeError("Windows x64 JIT source installation requires Clang and Windows SDK")
    out = work / "bin/zincar-jit.exe"
    subprocess.run([clang, "--target=x86_64-pc-windows-msvc", "-fuse-ld=lld", "-O2", "-Wall",
                    "-Wextra", "-Werror", "-Xlinker", "/entry:wmainCRTStartup",
                    "-Xlinker", "/Brepro",
                    str(work / "tools/jit_windows.c"), "-o", str(out)],
                   cwd=work, check=True)
    return out.read_bytes()


def windows_bootstrap(install, *, source_root=None, result=None):
    """Always rebuild from staged text, even when the same pair is installed."""
    with tempfile.TemporaryDirectory(prefix="zincar-cold-") as tmp:
        work = Path(tmp)
        stage_sources(work, windows=True, source_root=source_root)
        system = Path(os.environ["SystemRoot"])
        system32 = system / "System32"
        env = {"SystemRoot": str(system), "PATH": str(system32),
               "COMSPEC": str(system32 / "cmd.exe"), "TEMP": tmp, "TMP": tmp}
        subprocess.run([sys.executable, "-I", "-B", "-S", "-X", "utf8",
                        "tools/windows_cold.py", "--staged"],
                       cwd=work, env=env, check=True)
        if install:
            compiler = (work / "bin/zincar1.exe").read_bytes()
            assembler = (work / "bin/zincar-as.exe").read_bytes()
            runner = build_windows_jit(work)
        copy_current(result, work / "bin/zincar1.exe", work / "bin/zincar-as.exe")
    if install:
        cache = Path(ROOT).resolve() / ".build/windows-x86_64"
        release = publish_windows(cache, compiler, assembler, runner)
        print(f"Installed verified Windows tools in {release}")
    else:
        print("Cold bootstrap passed (windows-x86_64); scratch products discarded")
    return 0


def copy_current(result, compiler, assembler):
    if result is not None:
        shutil.copyfile(compiler, result / "compiler")
        shutil.copyfile(assembler, result / "assembler")


def cold_bootstrap(target, *, source_root=None, result=None, prepared=None):
    """Audit the working sources, leaving the caller's build products untouched."""
    with tempfile.TemporaryDirectory(prefix="zincar-cold-") as tmp:
        work = Path(tmp)
        stage_sources(work, source_root=source_root)
        # In particular, never inherit a PYTHONPATH pointing at the working tree,
        # BOOTSTRAP_DIR pointing at a warm cache, or a compiler on the user's PATH.
        env = {"PY": sys.executable, "PATH": os.defpath,
               "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
               "ZINCAR_COLD_TIMING": "1"}
        for phase, cmd in (("driver rebuild", ["bin/zincar", "rebootstrap"]),
                           ("independent trust build", ["tools/bootstrap.py"])):
            start = perf_counter()
            subprocess.run([sys.executable, *cmd], cwd=work, env=env, check=True)
            print(f"Bootstrap timing: POSIX {phase} {(perf_counter() - start) * 1000:.0f} ms",
                  file=sys.stderr, flush=True)

        # Compare both build paths, not just three generations of a single path.
        # The release compiler is optimized; the test pair is the like-for-like one.
        cache = work / ".build"
        trust = cache / "bootstrap" / target
        pairs = [
            (cache / f"seed1.{target}", trust / "seed1"),
            (cache / f"seed-as.{target}", trust / "seed-as"),
            (cache / "test/zincar-as", trust / "zincar-as"),
            (cache / "test/zincar1", trust / "zincar1"),
            (trust / "zincar1", trust / "zincar2"),
            (trust / "zincar2", trust / "zincar3"),
            (trust / "zincar2.s", trust / "zincar3.s"),
        ]
        for left, right in pairs:
            data = left.read_bytes()
            if not data or data != right.read_bytes():
                raise ValueError(f"mismatch: {left.relative_to(cache)} vs {right.relative_to(cache)}")
            print(f"{hashlib.sha256(data).hexdigest()}  {left.relative_to(cache)}")
        check = runpy.run_path(str(work / "tests/bootstrap_token_anchor.py"))
        anchors = cache / "anchor"
        old = anchors / check["OLD"]
        new = anchors / check["DYNAMIC"]
        check["verify"](work, target, old / "zincar1", new / "zincar1", new / "zincar-as")
        functions = anchors / check["FUNCTION_DYNAMIC"]
        check["verify_functions"](work, target, new / "zincar1",
                                  functions / "zincar1", functions / "zincar-as")
        for gate in ("capacity_gate.py", "stack_gate.py", "frame_gate.py", "guard_gate.py"):
            subprocess.run([sys.executable, "-I", "-B", "tools/" + gate, target,
                            str(trust / "zincar3"), str(trust / "zincar-as")],
                           cwd=work, env=env, check=True)
        copy_current(result, trust / "zincar3", trust / "zincar-as")
        if prepared is not None:
            # Canonicalize only our own temporary root (/var on macOS), not
            # the .build leaf. Consumers reject symlinked tool/cache entries.
            prepared(work.resolve(strict=True) / ".build")
    print(f"Cold bootstrap passed ({target}); scratch products discarded")
    return 0


def install_jit_tools(root, target, c1, asm):
    """Build and install version-paired macOS JIT tools during source installation."""
    if target not in ("macos-aarch64", "macos-x86_64"):
        return
    root = Path(root)
    cache = root / ".build"
    jt = runpy.run_path(str(root / "tools/jit_tools.py"))
    clang = shutil.which("clang") or shutil.which("cc")
    if not clang:
        raise RuntimeError("macOS JIT installation requires clang to build its runner")
    stack = runpy.run_path(str(root / "tools/tool_policy.py"))["COMPILER_STACK"]
    os.makedirs(cache, exist_ok=True)
    if target == "macos-x86_64":
        with tempfile.TemporaryDirectory(prefix=".jit-install-", dir=cache) as scratch:
            runner = Path(scratch) / jt["INTEL_RUNNER"]
            subprocess.run([clang, "-arch", "x86_64", "-O2", "-Wall", "-Wextra", "-Werror",
                            "-o", str(runner), str(root / "tools/jit_macos_intel.c")],
                           cwd=root, check=True)
            os.replace(runner, cache / jt["INTEL_RUNNER"])
        jt["write_manifest"](root, cache, target)
        print("Installed Intel JIT runner:", cache / jt["INTEL_RUNNER"])
        return
    with tempfile.TemporaryDirectory(prefix=".jit-install-", dir=cache) as scratch:
        tmp = Path(scratch)
        cas = tmp / "jitc.cas"
        jitc = tmp / jt["JITC_NAME"]
        runner = tmp / jt["RUNNER_NAME"]
        jit_modules = runpy.run_path(str(root / "tools/tool_policy.py"))["live_jitc_module_args"]()
        with open(cas, "wb") as out:
            rc = subprocess.run([c1, "compiler/jitc.zcr", "--target=macos-aarch64", "--opt", stack,
                                 *jit_modules],
                                cwd=root, stdout=out).returncode
        if rc != 0:
            raise RuntimeError("failed to compile compiler/jitc.zcr with installed compiler")
        with open(jitc, "wb") as out:
            rc = subprocess.run([asm, str(cas), "--target=macos-aarch64"],
                                cwd=root, stdout=out).returncode
        if rc != 0:
            raise RuntimeError("failed to assemble installed JIT compiler")
        os.chmod(jitc, 0o755)
        rc = subprocess.run([clang, "-O2", "-Wall", "-Wextra", "-Werror", "-o", str(runner),
                             str(root / "tools/jit_runner.c")], cwd=root).returncode
        if rc != 0:
            raise RuntimeError("failed to compile tools/jit_runner.c for installed JIT runner")
        os.chmod(runner, 0o755)
        os.replace(jitc, cache / jt["JITC_NAME"])
        os.replace(runner, cache / jt["RUNNER_NAME"])
    jt["write_manifest"](root, cache)
    print("Installed JIT tools: %s / %s" %
          (cache / jt["JITC_NAME"], cache / jt["RUNNER_NAME"]))


def publish_posix_install(root, target, compiler, assembler):
    """Publish a previously built tool pair and build fresh host JIT support."""
    cache = Path(root) / ".build"
    suffix = {"linux-x86_64": "", "macos-x86_64": ".macos",
              "macos-aarch64": ".aarch64"}[target]
    c1, asm = (cache / ("zincar1" + suffix), cache / ("zincar-as" + suffix))
    cache.mkdir(parents=True, exist_ok=True)
    shutil.copy(compiler, c1)
    c1.chmod(0o755)
    shutil.copy(assembler, asm)
    asm.chmod(0o755)
    print("Installed to %s / %s" % (c1, asm))
    if target == "linux-x86_64":
        linux_jit = runpy.run_path(str(Path(root) / "tools/jit_linux.py"))
        linux_jit["write_manifest"](root, cache)
    else:
        install_jit_tools(root, target, c1, asm)


def main(argv):
    usage = "usage: tools/bootstrap.py [--install | --cold]"
    if argv in (["-h"], ["--help"]):
        print(usage)
        return 0
    if argv not in ([], ["--install"], ["--cold"]):
        print(usage, file=sys.stderr)
        return 2
    install = argv == ["--install"]

    target = host_target()
    if (platform.system(), platform.machine()) == ("Linux", "aarch64"):
        sys.stderr.write("Linux AArch64 source bootstrap is not implemented; provision a verified "
                         "cross-built package with python3 tools/jit_linux.py --install-cross PACKAGE.\n")
        return 2
    if not target:
        sys.stderr.write("Unsupported host: %s/%s\n" % (platform.system(), platform.machine()))
        return 2

    if not argv and target == "windows-x86_64":
        sys.stderr.write("Windows: use --cold to verify or --install to install for bin/zincar.cmd.\n")
        return 2

    if argv == ["--cold"] or target == "windows-x86_64":
        try:
            audit_anchors()
            if target == "windows-x86_64":
                return windows_bootstrap(install)
            return cold_bootstrap(target)
        except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
            sys.stderr.write(f"bootstrap {argv[0]} failed: {exc}\n")
            return 1

    py = python_for_seed()
    if not py:
        sys.stderr.write("bootstrap: needs Python 3.9+ (set PY to an interpreter)\n")
        return 2

    out = os.environ.get("BOOTSTRAP_DIR") or os.path.join(ROOT, ".build/bootstrap", target)
    os.makedirs(out, exist_ok=True)
    driver = os.path.join(out, "bootstrap")

    stack = runpy.run_path(os.path.join(ROOT, "tools/tool_policy.py"))["LIVE_COMPILER_STACK"]
    # The trust driver uses raw startup/ABI operations; keep that mode
    # explicit at the public launcher boundary.
    rc = subprocess.run([py, os.path.join(ROOT, "bin/zincar"), "build",
                         os.path.join(ROOT, "tests/bootstrap.zcr"), "--raw",
                         "--target=" + target, stack, "-o", driver], cwd=ROOT).returncode
    if rc != 0:
        return rc

    rc = subprocess.run([driver, py, os.environ.get("PATH", ""), target, out], cwd=ROOT).returncode
    if rc != 0:
        return rc

    if install:
        try:
            publish_posix_install(ROOT, target, os.path.join(out, "zincar1"),
                                  os.path.join(out, "zincar-as"))
        except (OSError, RuntimeError, subprocess.CalledProcessError) as exc:
            sys.stderr.write("bootstrap --install failed: %s\n" % exc)
            return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))