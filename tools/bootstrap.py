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

from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, redirect_stderr, redirect_stdout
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


NATIVE_DRIVER_TARGETS = ("linux-x86_64", "macos-aarch64", "macos-x86_64")
NATIVE_DRIVER_MODULES = (
    "--module-source=tools/native_driver_core.zcr",
    "--module-source=compiler/stack_model.zcr",
    "--module-source=compiler/stack.zcr",
    "--module-source=compiler/as_arm64.zcr",
    "--module-source=compiler/as_span.zcr",
    "--module-source=compiler/as_symbol_sizes.zcr",
    "--module-source=compiler/as_branch.zcr",
)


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
        "tools/native_driver_host.c", "tools/native_driver_cabi.zcr", "tools/native_driver_core.zcr",
        "tools/fmt_cli.zcr", "tools/fmt_cli_core.zcr",
        "tools/fmt_io_posix.zcr", "tools/fmt_io_windows.zcr",
        "tools/fmt_core.zcr",
    )]
    for folder in ("asm0", "cc", "ir", "limits"):
        files.extend((root / folder).rglob("*.py"))
    # Windows stages its own runtime under seed/rt after the audit.
    files.extend((root / "seed").glob("*.zcr"))
    for folder in ("compiler", "rt", "lib", "tests/lib", "examples"):
        files.extend((root / folder).rglob("*.zcr"))
    # The legacy verifier stages its own source snapshots, not the native root.
    for anchor in (root / "bootstrap").iterdir():
        if anchor.name != "native" and anchor.is_dir():
            files.extend(anchor.rglob("*.zcr"))
            files.extend(anchor.rglob("*.modules"))
    files.extend((root / "bootstrap").glob("*/PROVENANCE.md"))
    if windows:
        files.extend(root / name for name in (
            "tools/windows_cold.py", "tools/windows_bridge.cas", "tools/jit_windows.c", "bin/zincar.cmd",
            "tools/native_driver_windows_cabi.zcr", "tools/native_driver_windows_core.zcr",
            "tools/native_driver_host_windows.c", "tools/package-native.sh", "LICENSE",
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


def build_windows_jit(work, source_root=None):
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
                    str(Path(source_root or work) / "tools/jit_windows.c"), "-o", str(out)],
                   cwd=work, check=True)
    return out.read_bytes()


class ColdReport:
    """Keep detailed diagnostics without flooding the normal verification output."""

    def __init__(self, target, verbose):
        self.verbose = verbose
        self.target = target
        self.start = perf_counter()

    def progress(self, message):
        print(message, file=sys.stderr, flush=True)

    def command(self, title, log, command, **kwargs):
        start = perf_counter()
        with log.open("wb") as output:
            result = subprocess.run(command, stdout=output, stderr=subprocess.STDOUT, **kwargs)
        return title, log, result.returncode, perf_counter() - start

    def finish(self, result):
        title, log, status, elapsed = result
        if self.verbose or status:
            with log.open("rb") as output:
                if status and not self.verbose:
                    output.seek(max(0, log.stat().st_size - 4096))
                for line in output:
                    print(line.decode("utf-8", errors="replace").rstrip(), file=sys.stderr)
        if status:
            raise RuntimeError(f"{title} exited with status {status}")
        if self.verbose:
            self.progress(f"  {title}: {elapsed:.2f}s")

    def passed(self):
        self.progress(f"Cold bootstrap passed ({self.target}, {perf_counter() - self.start:.1f}s). "
                      "No tools installed.")


@contextmanager
def cold_details(report, path):
    if report is None or report.verbose:
        yield
        return
    with path.open("w+", encoding="utf-8") as output:
        try:
            with redirect_stdout(output), redirect_stderr(output):
                yield
        except Exception:
            output.seek(0)
            for line in output:
                print(line, end="", file=sys.stderr)
            raise


def windows_bootstrap(install, *, source_root=None, result=None, report=None):
    """Always rebuild from staged text, even when the same pair is installed."""
    with tempfile.TemporaryDirectory(prefix="zincar-cold-") as tmp:
        work = Path(tmp)
        with cold_details(report, work / "sources.log"):
            stage_sources(work, windows=True, source_root=source_root)
        system = Path(os.environ["SystemRoot"])
        system32 = system / "System32"
        env = {"SystemRoot": str(system), "PATH": str(system32),
               "COMSPEC": str(system32 / "cmd.exe"), "TEMP": tmp, "TMP": tmp}
        command = [sys.executable, "-I", "-B", "-S", "-X", "utf8",
                   "tools/windows_cold.py", "--staged"]
        if report is None:
            subprocess.run(command, cwd=work, env=env, check=True)
        else:
            report.progress("[2/2] Rebuild tools and verify native execution")
            report.finish(report.command("Windows verification", work / "windows.log",
                                         command, cwd=work, env=env))
        if install:
            compiler = (work / "bin/zincar1.exe").read_bytes()
            assembler = (work / "bin/zincar-as.exe").read_bytes()
            runner = build_windows_jit(work)
        copy_current(result, work / "bin/zincar1.exe", work / "bin/zincar-as.exe")
    if install:
        cache = Path(ROOT).resolve() / ".build/windows-x86_64"
        release = publish_windows(cache, compiler, assembler, runner)
        print(f"Installed verified Windows tools in {release}")
    elif report is not None:
        report.passed()
    else:
        print("Cold bootstrap passed (windows-x86_64); scratch products discarded")
    return 0


def copy_current(result, compiler, assembler):
    if result is not None:
        shutil.copyfile(compiler, result / "compiler")
        shutil.copyfile(assembler, result / "assembler")


def cold_bootstrap(target, *, source_root=None, result=None, prepared=None, report=None):
    """Audit the working sources, leaving the caller's build products untouched."""
    with tempfile.TemporaryDirectory(prefix="zincar-cold-") as tmp:
        work = Path(tmp)
        with cold_details(report, work / "sources.log"):
            stage_sources(work, source_root=source_root)
        details = report or ColdReport(target, True)
        details.progress("[2/4] Rebuild compiler and assembler from source")
        # In particular, never inherit a PYTHONPATH pointing at the working tree,
        # BOOTSTRAP_DIR pointing at a warm cache, or a compiler on the user's PATH.
        env = {"PY": sys.executable, "PATH": os.defpath,
               "PYTHONNOUSERSITE": "1", "PYTHONDONTWRITEBYTECODE": "1",
               "ZINCAR_COLD_TIMING": "1"}
        details.finish(details.command("Source rebuild", work / "driver.log",
                                       [sys.executable, "bin/zincar", "rebootstrap"], cwd=work, env=env))

        cache = work / ".build"
        trust = cache / "bootstrap" / target
        anchors = cache / "anchor"
        details.progress("[3/4] Independently rebuild and compare compiler generations")
        # The independent driver needs the prepared launcher, but the historical
        # boundary checks use only frozen anchor binaries in their own scratch trees.
        with ThreadPoolExecutor(max_workers=1) as worker:
            build = worker.submit(details.command, "Independent source rebuild", work / "trust.log",
                                  [sys.executable, "tools/bootstrap.py"], cwd=work, env=env)
            with cold_details(report, work / "history.log"):
                check = runpy.run_path(str(work / "tests/bootstrap_token_anchor.py"))
                old = anchors / check["OLD"]
                new = anchors / check["DYNAMIC"]
                check["verify"](work, target, old / "zincar1", new / "zincar1", new / "zincar-as")
                functions = anchors / check["FUNCTION_DYNAMIC"]
                check["verify_functions"](work, target, new / "zincar1",
                                          functions / "zincar1", functions / "zincar-as")
            details.finish(build.result())

        # Compare both build paths, not just three generations of a single path.
        # The release compiler is optimized; the test pair is the like-for-like one.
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
            if details.verbose:
                print(f"{hashlib.sha256(data).hexdigest()}  {left.relative_to(cache)}")
        details.progress("[4/4] Verify capacity, stack, and frame behavior")
        # Each gate owns its test files. Limit parallelism to two jobs so large
        # compiler fixtures do not multiply the peak working set by four.
        gates = ("capacity_gate.py", "stack_gate.py", "frame_gate.py", "guard_gate.py")
        with ThreadPoolExecutor(max_workers=2) as workers:
            checks = [
                workers.submit(details.command, gate, work / (gate + ".log"),
                               [sys.executable, "-I", "-B", "tools/" + gate, target,
                                str(trust / "zincar3"), str(trust / "zincar-as")],
                               cwd=work, env=env)
                for gate in gates
            ]
            for check in checks:
                details.finish(check.result())
        copy_current(result, trust / "zincar3", trust / "zincar-as")
        if prepared is not None:
            # Canonicalize only our own temporary root (/var on macOS), not
            # the .build leaf. Consumers reject symlinked tool/cache entries.
            prepared(work.resolve(strict=True) / ".build")
    details.passed()
    return 0


def install_native_driver(root, target, c1, asm):
    """Build and publish the standalone native driver when the host toolchain permits.

    A missing Clang is a graceful skip: the source installer and Python/JIT
    launcher remain fully usable. A present Clang with a failing emission or
    link is an installation error so CI and developers see broken packaging.
    """
    if target not in NATIVE_DRIVER_TARGETS:
        return None
    root = Path(root)
    cache = root / ".build"
    clang = shutil.which("clang")
    if not clang:
        print("Standalone native driver skipped: clang not found in PATH")
        return None
    driver = runpy.run_path(str(root / "bin/zincar"))
    cache.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".native-install-", dir=cache) as scratch:
        tmp = Path(scratch)
        asm_path = tmp / "native-driver.s"
        bin_path = tmp / "zincar-native"
        mode = ("--emit=elf-asm" if target == "linux-x86_64" else
                "--emit=macho-intel-asm" if target == "macos-x86_64" else "--emit=asm")
        emit_args = [
            str(c1), "tools/native_driver_cabi.zcr", "--target=" + target, mode,
            "--c-abi", "--source-cwd=" + str(root.resolve()),
            "--stdlib-root=" + str((root / "lib").resolve()),
            *NATIVE_DRIVER_MODULES,
        ]
        with open(asm_path, "wb") as out:
            emitted = subprocess.run(emit_args, cwd=root, stdout=out,
                                     stderr=subprocess.PIPE)
        if emitted.returncode != 0:
            detail = emitted.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError("standalone native driver C-ABI emission failed: " +
                               (detail.splitlines()[-1] if detail else "exit %d" % emitted.returncode))
        link_args = [clang, "-O2"]
        if target == "linux-x86_64":
            link_args.extend(["-static", "-Wl,-z,noexecstack"])
        link_args.extend([str(root / "tools/native_driver_host.c"), str(asm_path),
                          "-o", str(bin_path)])
        linked = subprocess.run(link_args, cwd=root, stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE)
        if linked.returncode != 0:
            detail = linked.stderr.decode("utf-8", errors="replace").strip()
            raise RuntimeError("standalone native driver link failed: " +
                               (detail.splitlines()[-1] if detail else "exit %d" % linked.returncode))
        bin_path.chmod(0o755)
        # Publish binary and manifest under one lock so concurrent installs
        # cannot leave a manifest that describes another generation's bytes.
        import fcntl
        lock_path = cache / ".native-install.lock"
        with open(lock_path, "a+b") as lock:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
            os.replace(bin_path, cache / driver["NATIVE_DRIVER"])
            driver["write_native_manifest"](root, cache, target)
    return cache / driver["NATIVE_DRIVER"]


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
    if Path(compiler).resolve() != c1.resolve():
        shutil.copy(compiler, c1)
    c1.chmod(0o755)
    if Path(assembler).resolve() != asm.resolve():
        shutil.copy(assembler, asm)
    asm.chmod(0o755)
    print("Installed to %s / %s" % (c1, asm))
    if target == "linux-x86_64":
        linux_jit = runpy.run_path(str(Path(root) / "tools/jit_linux.py"))
        linux_jit["write_manifest"](root, cache)
    else:
        install_jit_tools(root, target, c1, asm)
    if target in NATIVE_DRIVER_TARGETS:
        native = install_native_driver(root, target, c1, asm)
        if native is not None:
            print("Installed standalone native driver:", native)


def install_from_native_root(target):
    """Adapt the verified native source export to the existing install layouts."""
    root = Path(ROOT).resolve()
    if target != "windows-x86_64":
        # Publish the same verified current development tools used by AOT.
        # A later ordinary build must not replace an installed pair behind
        # the JIT manifest. The unoptimized test pair remains separately
        # checked against the auditable root by the checkout builder.
        tools = runpy.run_path(str(root / "bin/zincar"))["Tools"](target, "native")
        tools.ensure_native_tools()
        publish_posix_install(root, target, tools.c1, tools.asm)
        return 0
    with tempfile.TemporaryDirectory(prefix="zincar-native-install-") as tmp:
        work = Path(tmp).resolve()
        pair = work / "verified"
        subprocess.run(["pwsh", "-NoProfile", "-File", str(root / "tools/bootstrap.ps1"),
                        "-Toolchain", str(pair)], cwd=root, check=True)
        (work / "bin").mkdir()
        runner = build_windows_jit(work, source_root=root)
        cache = root / ".build/windows-x86_64"
        release = publish_windows(cache, (pair / "zincar1.exe").read_bytes(),
                                  (pair / "zincar-as.exe").read_bytes(), runner)
        print(f"Installed verified Windows tools in {release}")
    return 0


def main(argv):
    usage = "usage: tools/bootstrap.py [--install | --cold [--verbose]]"
    if argv in (["-h"], ["--help"]):
        print(usage)
        return 0
    cold = argv in (["--cold"], ["--cold", "--verbose"])
    if not cold and argv not in ([], ["--install"]):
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

    # The source-only entry owns cold proof. Keep the historical oracle
    # available while the lock is present; do not fall back on invalid locks.
    if not os.path.lexists(os.path.join(ROOT, "bootstrap.lock")):
        try:
            if install:
                return install_from_native_root(target)
            if cold:
                if target == "windows-x86_64":
                    command = ["pwsh", "-NoProfile", "-File",
                               os.path.join(ROOT, "tools/bootstrap.ps1"), "-Cold"]
                    if "--verbose" in argv:
                        command.append("-VerboseOutput")
                else:
                    command = ["sh", os.path.join(ROOT, "tools/bootstrap.sh"), "--cold"]
                    if "--verbose" in argv:
                        command.append("--verbose")
                return subprocess.run(command, cwd=ROOT).returncode
            sys.stderr.write("Use --cold to verify or --install to install native source tools.\n")
            return 2
        except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
            sys.stderr.write(f"bootstrap {argv[0]} failed: {exc}\n")
            return 1

    if not argv and target == "windows-x86_64":
        sys.stderr.write("Windows: use --cold to verify or --install to install for bin/zincar.cmd.\n")
        return 2

    if cold or target == "windows-x86_64":
        phase = "source inspection"
        try:
            if not cold:
                audit_anchors()
                phase = "installation"
                return windows_bootstrap(install)
            report = ColdReport(target, "--verbose" in argv)
            report.progress(f"Zincar cold bootstrap ({target})")
            steps = 2 if target == "windows-x86_64" else 4
            report.progress(f"[1/{steps}] Check frozen sources")
            with tempfile.TemporaryDirectory(prefix="zincar-audit-") as tmp:
                with cold_details(report, Path(tmp) / "audit.log"):
                    audit_anchors()
            phase = "verification"
            if target == "windows-x86_64":
                return windows_bootstrap(False, report=report)
            return cold_bootstrap(target, report=report)
        except (OSError, RuntimeError, ValueError, subprocess.CalledProcessError) as exc:
            sys.stderr.write(f"bootstrap {argv[0]} failed during {phase}: {exc}\n")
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
