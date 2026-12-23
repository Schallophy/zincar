"""Prepare or verify a pinned, host-native frozen bootstrap artifact.

The directory is not an authority. The verifier must get the manifest SHA-256
from trusted base configuration, not from the producer's artifact directory or
PR-controlled metadata. No archive is unpacked.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import re
import runpy
import shutil
import stat
import subprocess
import sys
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
BOOT = runpy.run_path(str(ROOT / "tools/bootstrap.py"))
AUDIT = runpy.run_path(str(ROOT / "tools/anchor_audit.py"))
PY = [sys.executable, "-I", "-B", "-S", "-X", "utf8"]
TARGETS = {"linux-x86_64", "macos-aarch64", "macos-x86_64", "windows-x86_64"}
GATES = ("capacity_gate.py", "stack_gate.py", "frame_gate.py", "guard_gate.py")
OLD = "2026.12.16-af4dba5"
DYNAMIC = "2026.12.17-4a819fd"
FUNCTION_DYNAMIC = "2026.12.17-a826ad7"
ARTIFACT_FORMAT = "zincar-frozen-anchor-v3"
NATIVE_ARTIFACT_FORMAT = "zincar-native-source-v1"
MAX_TOOL = 16 * 1024 * 1024
MAX_MANIFEST = 128 * 1024
DIGEST = re.compile(r"[a-f0-9]{64}")


def sha(data):
    return hashlib.sha256(data).hexdigest()


def json_bytes(data):
    return (json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
            + "\n").encode("ascii")


def normal_entry(path, want):
    info = path.lstat()
    if (not want(info.st_mode) or
            getattr(info, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)):
        raise ValueError(f"expected a regular artifact entry: {path}")
    return info


def read_regular(path, maximum):
    info = normal_entry(path, stat.S_ISREG)
    if not 0 < info.st_size <= maximum:
        raise ValueError(f"invalid size for {path.name}")
    # Copy verified bytes to a private stage; never execute a path under the
    # artifact directory. O_NOFOLLOW also closes a leaf symlink race on POSIX.
    flags = os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    with os.fdopen(os.open(path, flags), "rb") as stream:
        opened = os.fstat(stream.fileno())
        if not stat.S_ISREG(opened.st_mode):
            raise ValueError(f"expected a regular file: {path.name}")
        data = stream.read(maximum + 1)
    if len(data) != info.st_size or len(data) > maximum:
        raise ValueError(f"artifact size changed: {path.name}")
    return data


def tool_names(target):
    ext = ".exe" if target == "windows-x86_64" else ""
    return tuple(name + ext for name in ("compiler", "assembler", "token_predecessor",
                                         "token_dynamic", "token_assembler",
                                         "function_compiler", "function_assembler"))


def native_names(target):
    ext = ".exe" if target == "windows-x86_64" else ""
    return ("compiler" + ext, "assembler" + ext, "source.manifest")


def native_identity(root, target, revision, source_manifest):
    """Verify the source inventory using only the exact trusted base checkout."""
    root = Path(root).resolve(strict=True)
    if target not in TARGETS or not re.fullmatch(r"[0-9a-f]{40}", revision):
        raise ValueError("invalid native predecessor target or revision")
    if os.path.lexists(root / "bootstrap.lock"):
        raise ValueError("native predecessor requires the native source-root checkout")
    if not isinstance(source_manifest, bytes) or not 0 < len(source_manifest) <= MAX_MANIFEST:
        raise ValueError("invalid native source manifest size")
    # Never use the source manifest to choose commands or paths. The root's
    # own inventory verifier enumerates the allowed files before checking hashes.
    with tempfile.TemporaryDirectory(prefix="zincar-native-recipe-") as directory:
        manifest = Path(directory) / "source.manifest"
        manifest.write_bytes(source_manifest)
        if target == "windows-x86_64":
            command = ["pwsh", "-NoProfile", "-File", str(root / "tools/bootstrap.ps1"),
                       "-VerifySources", str(manifest)]
        else:
            command = ["sh", str(root / "tools/bootstrap.sh"), "--verify-sources", str(manifest)]
        subprocess.run(command, cwd=root, check=True)
    return {"format": NATIVE_ARTIFACT_FORMAT, "target": target,
            "revision": revision, "source_manifest_sha256": sha(source_manifest)}


def require_transitions(chain):
    """Require the original adjacent test stages even after a newer freeze."""
    names = [row["name"] for row in chain]
    pinned = [OLD, DYNAMIC, FUNCTION_DYNAMIC]
    if (any(names.count(name) != 1 for name in pinned)
            or names[names.index(OLD):names.index(OLD) + len(pinned)] != pinned):
        raise ValueError("artifact requires the pinned lexer/AST and function transitions")


def identity(work, target):
    """The source-only recipe, including every text input to the frozen chain."""
    chain = AUDIT["verify"](work)
    require_transitions(chain)
    inputs = [work / name for name in (
        "bootstrap.lock", "tools/bootstrap_seed.json", "tools/bootstrap_anchors.json",
        "tools/bootstrap.py", "tools/anchor_audit.py", "tools/anchor_artifact.py",
        "tools/tool_policy.py", "tests/bootstrap_token_anchor.py", "tests/bootstrap.zcr",
        "compiler/limits.zcr", "examples/hello.zcr", "bin/zincar", "zincarc",
    )]
    for folder in ("asm0", "cc", "ir", "limits"):
        inputs.extend((work / folder).rglob("*.py"))
    for folder in ("rt", "seed"):
        inputs.extend((work / folder).rglob("*.zcr"))
    if target == "windows-x86_64":
        inputs.extend((work / "tools" / name
                       for name in ("windows_cold.py", "windows_bridge.cas")))
    hashes = {}
    for path in inputs:
        if path.resolve() != path:
            raise ValueError(f"unexpected recipe symlink: {path}")
        hashes[path.relative_to(work).as_posix()] = sha(read_regular(path, MAX_TOOL))
    return {"format": ARTIFACT_FORMAT, "target": target,
            "chain": chain, "recipe": hashes}


def environment(target, work):
    if target == "windows-x86_64":
        system = Path(os.environ["SystemRoot"])
        sys32 = system / "System32"
        return {"SystemRoot": str(system), "PATH": str(sys32),
                "COMSPEC": str(sys32 / "cmd.exe"),
                "TEMP": str(work), "TMP": str(work)}
    return {"PY": sys.executable, "PATH": os.defpath, "PYTHONNOUSERSITE": "1",
            "PYTHONDONTWRITEBYTECODE": "1"}


def stage(work, target, sources):
    BOOT["stage_sources"](work, windows=target == "windows-x86_64", source_root=sources)
    # This code comes from the verifier checkout; never import its counterpart
    # from an untrusted PR for artifact authorization.
    shutil.copyfile(__file__, work / "tools/anchor_artifact.py")
    return identity(work, target)


def metadata(path, target, source_identity, trusted_sha):
    normal_entry(path, stat.S_ISDIR)
    names = (native_names(target) if source_identity.get("format") == NATIVE_ARTIFACT_FORMAT
             else tool_names(target))
    missing = {"manifest.json", *names}
    for entry in path.iterdir():
        if entry.name not in missing:
            raise ValueError("unexpected file inventory in anchor artifact")
        missing.remove(entry.name)
    if "manifest.json" in missing:
        raise ValueError("unexpected file inventory in anchor artifact")
    raw = read_regular(path / "manifest.json", MAX_MANIFEST)
    if sha(raw) != trusted_sha:
        raise ValueError("anchor manifest does not match the trusted pin")
    manifest = json.loads(raw)
    if not isinstance(manifest, dict) or json_bytes(manifest) != raw:
        raise ValueError("invalid canonical anchor manifest")
    if manifest.get("format") == "zincar-frozen-anchor-v2":
        raise ValueError("anchor artifact v2 has no separate pinned function pair; "
                         "use a trusted v3 artifact or run source-only cold bootstrap")
    if missing:
        raise ValueError("unexpected file inventory in anchor artifact")
    pinned = manifest.pop("tools", None)
    if manifest != source_identity or not isinstance(pinned, dict) or set(pinned) != set(names):
        raise ValueError("anchor source recipe, target, or tool inventory mismatch")
    if not all(isinstance(v, str) and DIGEST.fullmatch(v) for v in pinned.values()):
        raise ValueError("invalid anchor tool digest")
    verified = {}
    for name in names:
        data = read_regular(path / name, MAX_TOOL)
        if sha(data) != pinned[name]:
            raise ValueError(f"anchor tool digest mismatch: {name}")
        verified[name] = data
    if (source_identity.get("format") == NATIVE_ARTIFACT_FORMAT and
            sha(verified["source.manifest"]) != source_identity["source_manifest_sha256"]):
        raise ValueError("native source manifest digest mismatch")
    return verified


def bundle_dir(work, target):
    # Worker output or exclusively parent-verified/cache-free inputs.
    return work / "frozen-tools", tool_names(target)


def worker(work, mode, target):
    if not work.name.startswith("zincar-cold-") or (work / ".git").exists():
        raise ValueError("anchor worker must use a private source-only staging directory")
    folder, names = bundle_dir(work, target)
    windows = target == "windows-x86_64"
    win = runpy.run_path(str(work / "tools/windows_cold.py")) if windows else None
    tools = None
    if not windows:
        tools = runpy.run_path(str(work / "bin/zincar"))["Tools"](target, "auto")
    if mode == "build-frozen":
        if windows:
            pair = win["frozen"]()
            stages = work / "stages"
            compiler_name, assembler_name = "main.exe", "as.exe"
        else:
            pair = tools.ensure_anchor()
            stages = work / ".build/anchor"
            compiler_name, assembler_name = "zincar1", "zincar-as"
        token_pair = (stages / DYNAMIC / compiler_name, stages / DYNAMIC / assembler_name)
        function_pair = (stages / FUNCTION_DYNAMIC / compiler_name,
                         stages / FUNCTION_DYNAMIC / assembler_name)
        folder.mkdir()
        for source, name in zip((*pair, stages / OLD / compiler_name, *token_pair,
                                 *function_pair), names):
            shutil.copyfile(source, folder / name)
    elif mode == "verify-current":
        (compiler, assembler, token_previous, token_compiler, token_assembler,
         function_compiler, function_assembler) = (folder / name for name in names)
        frozen = (compiler, assembler)
        token_pair = (token_compiler, token_assembler)
        function_pair = (function_compiler, function_assembler)
        if windows:
            # Existing full Windows current-tool native checks and policy gates.
            win["verify_current"](frozen, token_previous, token_pair, function_pair)
            pair = (work / "bin/zincar1.exe", work / "bin/zincar-as.exe")
        else:
            pair = verify_posix(work, target, tools, frozen, token_previous, token_pair, function_pair)
        receipt = work / "current-receipt"
        receipt.mkdir()
        BOOT["copy_current"](receipt, *pair)
    else:
        raise ValueError("unknown staged worker phase")


def verify_posix(work, target, tools, frozen, token_previous=None, token_pair=None,
                 function_pair=None, *, native_manifest=None, identical_sources=False):
    compiler, assembler = frozen
    start = perf_counter()
    tag = "--target=" + target
    test = work / ".build/test"
    test.mkdir(parents=True)
    label = (tools.anchor_label() if native_manifest is None else
             "native-predecessor:" + sha(native_manifest.read_bytes()))
    compiler1, assembler1 = test / "zincar1", test / "zincar-as"
    if identical_sources:
        if native_manifest is None:
            raise ValueError("identical-source reuse requires a native manifest")
        shutil.copy2(compiler, compiler1)
        shutil.copy2(assembler, assembler1)
        tools.set_live_main_origin(str(compiler1), label, tools.live_main_args())
        tools.set_live_main_origin(str(assembler1), label, tools.live_as_args())
    elif tools.build_test_tools(str(compiler), str(assembler), label) != 0:
        raise ValueError("could not reconstruct PR compiler and assembler")

    def run(argv, status=0):
        p = subprocess.run(argv, cwd=work, capture_output=True, timeout=120)
        if p.returncode != status or p.stderr:
            raise ValueError(f"{argv}: expected exit {status}; got {p.returncode}: {p.stderr[-1200:]!r}")
        return p.stdout

    def compile_file(build_with, source, output, flags=(), assemble_with=assembler1):
        cas = output.with_suffix(".s")
        code = run([build_with, source, tag, *flags])
        cas.write_bytes(code)
        data = run([assemble_with, cas, tag])
        output.write_bytes(data)
        output.chmod(0o700)
        return code, data

    policy = runpy.run_path(str(work / "tools/tool_policy.py"))
    main_flags = [policy["COMPILER_STACK"], *policy["live_main_module_args"]()]
    if identical_sources:
        # The authenticated upstream producer already proved the exact inputs
        # from independent roots. Rebuild only the unpublished backend tool;
        # the optimized tools, application probes, fresh base compiler byte
        # comparison and live policy gates still run below.
        compiler3 = compiler1
        backend = test / "zincar-be"
        compile_file(compiler1, "compiler/asmprint.zcr", backend, main_flags)
        tools.set_live_main_origin(str(backend), label, tools.live_main_args())
        print("FAST TRUST: exact native source inventory unchanged; reusing independently verified compiler and assembler", flush=True)
    else:
        compiler2, compiler3 = test / "zincar2", test / "zincar3"
        a, second = compile_file(compiler1, "compiler/main.zcr", compiler2, main_flags)
        b, third = compile_file(compiler2, "compiler/main.zcr", compiler3, main_flags)
        if not second or second != third or second != compiler1.read_bytes() or a != b:
            raise ValueError("current-tool generations do not converge")
    if native_manifest is not None and not identical_sources:
        _, assembler2 = compile_file(compiler1, "compiler/as.zcr", test / "as2",
                                     [policy["COMPILER_STACK"], *policy["live_as_module_args"]()])
        _, assembler3 = compile_file(compiler3, "compiler/as.zcr", test / "as3",
                                     [policy["COMPILER_STACK"], *policy["live_as_module_args"]()],
                                     assemble_with=test / "as2")
        if not assembler2 or assembler2 != assembler3 or assembler2 != assembler1.read_bytes():
            raise ValueError("current assembler generations do not converge")
    for source, want in (("examples/fib.zcr", 55), ("examples/samples.zcr", 42),
                         ("examples/result.zcr", 42)):
        probe = test / "probe"
        compile_file(compiler3, source, probe)
        run([probe], status=want)
    phase = ("Fast identical-source probes and backend build" if identical_sources
             else "Fast current reconstruction and convergence")
    print(f"{phase}: {perf_counter() - start:.3f} s", flush=True)

    if native_manifest is not None:
        start = perf_counter()
        modules = tools.live_main_args()
        stack = tools.tool_stack_args(str(compiler3))
        source = str(work / "compiler/main.zcr")
        base_args = [str(compiler3), source, tag, *stack, *modules]
        opt_args = [str(compiler3), source, "--opt", tag, policy["COMPILER_STACK"], *modules]
        # All three translations consume the same verified compiler and
        # immutable source tree. The optimized translation may use compiler3
        # because the freshly assembled base must be byte-identical to it.
        # Never publish a checkout receipt until that comparison succeeds.
        with ThreadPoolExecutor(max_workers=min(3, os.cpu_count() or 1)) as pool:
            asm_job = pool.submit(tools.build_asm, str(compiler3), str(assembler1), label)
            base_job = pool.submit(tools.capture_stage, base_args, cwd=str(work))
            opt_job = pool.submit(tools.capture_stage, opt_args, cwd=str(work))
            asm_rc = asm_job.result()
            base_rc, base_cas = base_job.result()
            opt_rc, opt_cas = opt_job.result()
            if asm_rc or base_rc or opt_rc:
                raise ValueError("could not translate current native checkout tools")
            # Both assemblies depend on the newly built optimized assembler.
            base_out = pool.submit(tools.assemble_bytes, tools.asm, base_cas, tools.base)
            opt_out = pool.submit(tools.assemble_bytes, tools.asm, opt_cas, tools.c1)
            base_status, opt_status = base_out.result(), opt_out.result()
            if base_status or opt_status:
                raise ValueError("could not assemble current native checkout tools")
        if Path(tools.base).read_bytes() != compiler3.read_bytes():
            raise ValueError("current base compiler differs from verified pair")
        tools.set_live_main_origin(tools.base, label, modules)
        tools.set_live_main_origin(tools.c1, "opt:" + label, modules)
        subprocess.run(["sh", "tools/checkout-bootstrap-cache.sh", "record",
                        native_manifest], cwd=work, check=True)
        print(f"Fast native checkout tool setup: {perf_counter() - start:.3f} s", flush=True)
        start = perf_counter()
    else:
        # Some policy gates call the public launcher. Give it its normal live
        # optimized tool pair, built only in this private PR stage. Otherwise
        # its own cold-start path silently replays all historical anchors.
        start = perf_counter()
        if tools.build_asm(str(compiler), str(assembler), tools.anchor_label()) != 0:
            raise ValueError("could not reconstruct the public launcher assembler")
        shutil.copy2(compiler1, tools.base)
        tools.set_live_main_origin(tools.base, tools.anchor_label(), tools.live_main_args())
        tools.ensure_tools()  # still builds the small seed to preserve launcher behavior
        print(f"Fast public-tool setup (including original seed): {perf_counter() - start:.3f} s", flush=True)

        start = perf_counter()
        token = runpy.run_path(str(work / "tests/bootstrap_token_anchor.py"))
        token["verify"](work, target, token_previous, *token_pair)
        token["verify_functions"](work, target, token_pair[0], *function_pair)
    if native_manifest is not None:
        native_posix_gates(work, target, compiler3, assembler1)
    else:
        for gate in GATES:
            subprocess.run([*PY, "tools/" + gate, target, compiler3, assembler1],
                           cwd=work, check=True)
    if (work / ".build/anchor").exists():
        raise ValueError("unexpected historical anchor replay during fast verification")
    print(f"Fast native policy gates: {perf_counter() - start:.3f} s", flush=True)
    if identical_sources:
        print("FAST TRUST PASS: identical-source predecessor, current base compiler parity and native gates; no anchor replay", flush=True)
    else:
        print("FAST TRUST PASS: current three-generation convergence and native gates; no anchor replay", flush=True)
    return compiler3, assembler1


def native_posix_gates(work, target, compiler, assembler):
    """Run independent fixture directories against an immutable prepared pair."""
    receipt = work / ".build" / f"native-checkout.{target}.sha256"
    check = ["sh", "tools/checkout-bootstrap-cache.sh", "check"]
    subprocess.run(check, cwd=work, check=True)
    before = (receipt.read_bytes(), Path(compiler).read_bytes(), Path(assembler).read_bytes())

    run_native_policy_gates(work, target, compiler, assembler)
    if before != (receipt.read_bytes(), Path(compiler).read_bytes(), Path(assembler).read_bytes()):
        raise ValueError("native policy gates changed the verified tools or receipt")
    subprocess.run(check, cwd=work, check=True)


def run_native_policy_gates(work, target, compiler, assembler):
    """Run independent fixture directories; every actual subprocess must pass."""
    def gate_output(gate):
        return subprocess.run([*PY, "tools/" + gate, target, compiler, assembler],
                              cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)

    # The gates create distinct mkdtemp source/build paths. Their public
    # launcher calls consume the checked receipt or published generation
    # and cannot legitimately reconstruct current tools. Each subprocess must actually exit zero.
    workers = min(len(GATES), os.cpu_count() or 1)
    with ThreadPoolExecutor(max_workers=workers) as pool:
        results = list(pool.map(gate_output, GATES))
    for gate, result in zip(GATES, results):
        print(f"--- native policy gate {gate} (exit {result.returncode}) ---", flush=True)
        print(result.stdout.decode("utf-8", "replace"), end="", flush=True)
    for result in results:
        result.check_returncode()


def native_windows_gates(work, target, compiler, assembler):
    """Verify the immutable published Win64 generation around shared gates."""
    if target != "windows-x86_64":
        raise ValueError("native Windows gates require Win64")
    cache = work / ".build/windows-x86_64"
    marker = cache / "current"

    def snapshot():
        current = read_regular(marker, 128)
        tag = current.decode("ascii").strip()
        if not DIGEST.fullmatch(tag):
            raise ValueError("invalid Windows native gate generation")
        generation = cache / tag
        if generation.resolve(strict=True) != generation:
            raise ValueError("redirected Windows native gate generation")
        names = ("zincar1.exe", "zincar-as.exe")
        jit = generation / "zincar-jit.exe"
        if os.path.lexists(jit):
            names = (*names, jit.name)
        values = tuple(read_regular(generation / name, MAX_TOOL) for name in names)
        supplied = (read_regular(Path(compiler), MAX_TOOL), read_regular(Path(assembler), MAX_TOOL))
        if supplied != values[:2] or sha(b"".join(hashlib.sha256(value).digest() for value in values)) != tag:
            raise ValueError("published Windows policy gate generation differs from verified pair")
        return current, values

    before = snapshot()
    run_native_policy_gates(work, target, compiler, assembler)
    if before != snapshot():
        raise ValueError("native Windows policy gates changed the verified generation")


@contextmanager
def isolated_process(work, target):
    cwd = Path.cwd()
    saved = os.environ.copy()
    env = environment(target, work)
    try:
        os.environ.clear()
        os.environ.update(env)
        os.chdir(work)
        yield
    finally:
        os.chdir(cwd)
        os.environ.clear()
        os.environ.update(saved)


def invoke_worker(work, target, mode):
    with isolated_process(work, target):
        worker(work, mode, target)


def produce(artifact, sources, target):
    if artifact.is_relative_to(sources):
        raise ValueError("store anchor artifacts outside the source checkout")
    with tempfile.TemporaryDirectory(prefix="zincar-cold-") as tmp:
        work = Path(tmp).resolve()
        source = stage(work, target, sources)
        invoke_worker(work, target, "build-frozen")
        folder, names = bundle_dir(work, target)
        data = {name: read_regular(folder / name, MAX_TOOL) for name in names}
        manifest = json_bytes({**source, "tools": {name: sha(raw) for name, raw in data.items()}})
        artifact.mkdir()
        for name, raw in data.items():
            (artifact / name).write_bytes(raw)
        (artifact / "manifest.json").write_bytes(manifest)
    print("Candidate manifest SHA-256 (approve/pin separately): " + sha(manifest), flush=True)


def cold(sources, target, result=None):
    AUDIT["verify"](sources)
    if target == "windows-x86_64":
        return BOOT["windows_bootstrap"](False, source_root=sources, result=result)
    return BOOT["cold_bootstrap"](target, source_root=sources, result=result)


def verify(artifact, sources, target, expected, compare, *, result=None):
    if not DIGEST.fullmatch(expected):
        raise ValueError("supply an authoritative lowercase SHA-256 manifest pin")
    if result is not None and (result.is_relative_to(sources) or os.path.lexists(result)):
        raise ValueError("current pair needs a new directory outside the source checkout")
    if not os.path.lexists(artifact):
        print("Frozen artifact missing; using the normal source-only cold bootstrap", flush=True)
        if result is None:
            return cold(sources, target)
        with tempfile.TemporaryDirectory(prefix="zincar-current-", dir=result.parent) as tmp:
            private = Path(tmp) / "pair"
            private.mkdir(mode=0o700)
            code = cold(sources, target, result=private)
            if code == 0:
                finish_current(private, result)
            return code
    started = perf_counter()
    with tempfile.TemporaryDirectory(prefix="zincar-cold-") as tmp:
        work = Path(tmp).resolve()
        source = stage(work, target, sources)
        verified = metadata(artifact, target, source, expected)
        directory, _ = bundle_dir(work, target)
        directory.mkdir(mode=0o700)
        for name, data in verified.items():
            path = directory / name
            path.write_bytes(data)
            path.chmod(0o700)
        invoke_worker(work, target, "verify-current")
        receipt = work / "current-receipt"
        names = ("compiler", "assembler")
        for name in names:
            print(f"Current {name} SHA-256: {sha((receipt / name).read_bytes())}", flush=True)
        print(f"Fast verification total (without independent cold): {perf_counter() - started:.3f} s",
              flush=True)
        if compare:
            check = work / "independent-cold-receipt"
            check.mkdir()
            started = perf_counter()
            cold(sources, target, result=check)
            print(f"Independent cold comparison build: {perf_counter() - started:.3f} s", flush=True)
            for name in names:
                if (receipt / name).read_bytes() != (check / name).read_bytes():
                    raise ValueError(f"fast/cold current {name} bytes differ")
            print("FAST/COLD EXACT MATCH: current compiler and assembler", flush=True)
        if result is not None:
            finish_current(receipt, result)
    return 0


def finish_current(receipt, result):
    """Publish both validated files, or leave the requested path untouched."""
    with tempfile.TemporaryDirectory(prefix="zincar-publish-", dir=result.parent) as tmp:
        staged = Path(tmp) / "pair"
        staged.mkdir(mode=0o700)
        for name in ("compiler", "assembler"):
            out = staged / name
            out.write_bytes(read_regular(receipt / name, MAX_TOOL))
            out.chmod(0o700)
        # mkdir is exclusive. Do not replace an existing output, even an
        # empty directory created concurrently. CI always uses private paths.
        result.mkdir(mode=0o700)
        try:
            for name in ("compiler", "assembler"):
                (staged / name).replace(result / name)
        except BaseException:
            shutil.rmtree(result)
            raise


def main(argv):
    target = BOOT["host_target"]()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source-root", type=Path, default=ROOT,
                        help="source tree to consume from the trusted verifier checkout")
    subs = parser.add_subparsers(dest="command", required=True)
    for name in ("produce", "verify"):
        sub = subs.add_parser(name)
        sub.add_argument("artifact", type=Path)
        if name == "verify":
            sub.add_argument("--manifest-sha256", required=True)
            sub.add_argument("--compare-cold", action="store_true")
            sub.add_argument("--result", type=Path,
                             help="new directory for the verified current compiler and assembler")
    args = parser.parse_args(argv)
    if target not in TARGETS:
        raise ValueError("anchor artifact mode requires a supported native CI host")
    if target == "macos-x86_64":
        native_intel = runpy.run_path(str(ROOT / "tests/macho_intel_gate.py"))["native_intel"]
        if not native_intel():
            raise ValueError("anchor artifact mode requires untranslated Intel macOS")
    sources = args.source_root.resolve(strict=True)
    artifact = args.artifact.parent.resolve() / args.artifact.name
    if args.command == "produce":
        if os.path.lexists(artifact):
            raise ValueError(f"refusing to replace artifact: {artifact}")
        produce(artifact, sources, target)
        return 0
    result = (args.result.parent.resolve(strict=True) / args.result.name
              if args.result is not None else None)
    return verify(artifact, sources, target, args.manifest_sha256, args.compare_cold,
                  result=result)


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"anchor artifact: {exc}")
