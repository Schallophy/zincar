"""Build exact-HEAD tools from a verified trusted-main predecessor and test them.

The caller supplies independent archive and manifest pins discovered from the
trusted PR base and re-verified on this host against GitHub metadata. No
PR-generated current tool, receipt, or cache is ever used as a predecessor.
The verifier code itself runs from the trusted-base checkout; the exact HEAD
source tree is consumed only as source data.
"""
import argparse
import hashlib
import os
from pathlib import Path
import runpy
import signal
import stat
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter, sleep

ROOT = Path(__file__).resolve().parents[1]
FROZEN = runpy.run_path(str(ROOT / "tools/anchor_artifact.py"))
BUNDLE = runpy.run_path(str(ROOT / "tools/ci_anchor_bundle.py"))
PY = [sys.executable, "-I", "-B"]
SUFFIX = {"linux-x86_64": "", "macos-x86_64": ".macos", "macos-aarch64": ".aarch64"}
WINDOWS = "windows-x86_64"


def revision(root):
    return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()


def check_checkout(root, expected):
    if revision(root) != expected or os.path.lexists(root / ".build"):
        raise ValueError("fast CI needs an exact checkout before any build")
    if subprocess.check_output(["git", "status", "--porcelain", "--untracked-files=all"], cwd=root):
        raise ValueError("fast CI requires clean staged source")


def names(target, native=False):
    tail = SUFFIX[target]
    seed = (f"seed1.{target}", f"seed-as.{target}")
    live = ("zincar1" + tail, "zincar1.base" + tail, "zincar-as" + tail)
    strict = ("test/zincar1", "test/zincar-as", "test/zincar-be")
    return (() if native else seed) + live + strict, tuple(name + ".origin" for name in live + strict)


def read_prepared(cache, target, native=False):
    binaries, origins = names(target, native)
    data = {name: FROZEN["read_regular"](cache / name, FROZEN["MAX_TOOL"])
            for name in binaries}
    data.update({name: FROZEN["read_regular"](cache / name, 256) for name in origins})
    if native:
        for ext in ("sources", "sha256"):
            name = f"native-checkout.{target}.{ext}"
            data[name] = FROZEN["read_regular"](cache / name, FROZEN["MAX_MANIFEST"])
    return data


def materialize(root, target, payload):
    binaries, _ = names(target, not os.path.lexists(root / "bootstrap.lock"))
    dest = root / ".build"
    if os.path.lexists(dest):
        raise ValueError("fast CI destination is not clean")
    with tempfile.TemporaryDirectory(prefix=".ci-prep-", dir=root) as tmp:
        stage = Path(tmp) / "prepared"
        stage.mkdir(mode=0o700)
        for name, data in payload.items():
            path = stage / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
            path.chmod(0o700 if name in binaries else 0o600)
        stage.rename(dest)


def stage_native_checkout(source, work):
    """Copy exact tracked regular inputs, never the caller's cache."""
    files = subprocess.check_output(["git", "ls-files", "-z"], cwd=source).split(b"\0")
    for raw in files:
        if not raw:
            continue
        rel = Path(os.fsdecode(raw))
        path = source / rel
        if (rel.is_absolute() or ".." in rel.parts or path.resolve() != path
                or not path.is_file()):
            raise ValueError(f"unexpected tracked source entry: {rel}")
        FROZEN["normal_entry"](path, stat.S_ISREG)
        dest = work / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(path, dest)
    if os.path.lexists(work / "bootstrap.lock"):
        raise ValueError("native predecessor cannot reconstruct a historical checkout")


def native_baseline_inputs(args, target):
    if not args.base_sha or revision(ROOT) != args.base_sha:
        raise ValueError("native fast proof requires the exact trusted Git base")
    names = FROZEN["native_names"](target)
    entries = BUNDLE["read_archive"](args.archive, args.archive_sha256, names)
    identity = FROZEN["native_identity"](ROOT, target, args.base_sha,
                                         entries["source.manifest"])
    with tempfile.TemporaryDirectory(prefix="zincar-native-fast-") as tmp:
        parent = Path(tmp).resolve()
        folder = parent / "verified"
        BUNDLE["stage"](entries, folder)
        verified = FROZEN["metadata"](folder, target, identity, args.manifest_sha256)
        pair = tuple(folder / role for role in names[:2])
        for path in pair:
            path.write_bytes(verified[path.name])
            path.chmod(0o700)
        work = parent / "source"
        work.mkdir()
        stage_native_checkout(args.source_root, work)
        with FROZEN["isolated_process"](work, target):
            if target == WINDOWS:
                win = runpy.run_path(str(work / "tools/windows_cold.py"))
                win["native"](pair, False)
                current = tuple(work / "bin" / name for name in ("zincar1.exe", "zincar-as.exe"))
                result = tuple(FROZEN["read_regular"](path, FROZEN["MAX_TOOL"]) for path in current)
                FROZEN["BOOT"]["publish_windows"](work / ".build/windows-x86_64", *result)
                for gate in FROZEN["GATES"]:
                    subprocess.run([*PY, "tools/" + gate, target, *current], cwd=work, check=True)
            else:
                manifest = parent / "current.sources"
                with manifest.open("wb") as output:
                    subprocess.run(["sh", "tools/bootstrap.sh", "--manifest-only"],
                                   stdout=output, cwd=work, check=True)
                tools = runpy.run_path(str(work / "bin/zincar"))["Tools"](target, "native-auto")
                # Never allow candidate changes to the native source inventory
                # generator or policy to assert an identical input set.
                same_recipe = all((work / name).read_bytes() == (ROOT / name).read_bytes()
                                  for name in ("tools/bootstrap.sh", "tools/tool_policy.py", "bin/zincar"))
                identical = same_recipe and manifest.read_bytes() == verified["source.manifest"]
                current = FROZEN["verify_posix"](work, target, tools, pair, native_manifest=manifest,
                                                identical_sources=identical)
                result = read_prepared(work / ".build", target, native=True)
                for name, path in zip(("test/zincar1", "test/zincar-as"), current):
                    if result[name] != path.read_bytes():
                        raise ValueError("native fast proof and prepared pair disagree")
            if (work / ".build/anchor").exists():
                raise ValueError("native fast proof replayed historical anchors")
        return result


def baseline_inputs(args, target):
    native = not os.path.lexists(ROOT / "bootstrap.lock")
    if native != (not os.path.lexists(args.source_root / "bootstrap.lock")):
        raise ValueError("trusted predecessor and current checkout use different bootstrap roots")
    if native:
        return native_baseline_inputs(args, target)
    tool_names = FROZEN["tool_names"](target)
    entries = BUNDLE["read_archive"](args.archive, args.archive_sha256, tool_names)
    with tempfile.TemporaryDirectory(prefix="zincar-frozen-fetch-") as t:
        folder = Path(t).resolve() / "frozen"
        BUNDLE["stage"](entries, folder)
        with tempfile.TemporaryDirectory(prefix="zincar-cold-") as d:
            work = Path(d).resolve()
            recipe = FROZEN["stage"](work, target, args.source_root)
            verified = FROZEN["metadata"](folder, target, recipe, args.manifest_sha256)
            cache, _ = FROZEN["bundle_dir"](work, target)
            cache.mkdir(mode=0o700)
            for file, data in verified.items():
                out = cache / file
                out.write_bytes(data)
                out.chmod(0o700)
            FROZEN["invoke_worker"](work, target, "verify-current")
            current = work / "current-receipt"
            if target == WINDOWS:
                # The Windows verifier rebuilds and checks the exact-HEAD native
                # pair directly. Never reuse the frozen tools as the test pair.
                pair = tuple(FROZEN["read_regular"](current / role, FROZEN["MAX_TOOL"])
                             for role in ("compiler", "assembler"))
                built = tuple(FROZEN["read_regular"](work / "bin" / name, FROZEN["MAX_TOOL"])
                              for name in ("zincar1.exe", "zincar-as.exe"))
                if pair != built:
                    raise ValueError("fast proof and current prepared Windows pair disagree")
                return pair
            # Verify the current checkout's tool generation, convergence,
            # former limits, and policy gates before moving current tools.
            receipts = read_prepared(work / ".build", target)
            for cached, role in (("test/zincar1", "compiler"), ("test/zincar-as", "assembler")):
                if receipts[cached] != FROZEN["read_regular"](current / role, FROZEN["MAX_TOOL"]):
                    raise ValueError("fast proof and current prepared pair disagree")
            return receipts


def snapshot(root, target):
    d = root / ".build"
    if (d / "anchor").exists():
        raise ValueError("fast native test unexpectedly replayed frozen anchors")
    return {k: hashlib.sha256(v).hexdigest() for k, v in read_prepared(d, target, not os.path.lexists(root / "bootstrap.lock")).items()}


def prepare_installed(root, target, payload):
    materialize(root, target, payload)
    stage = root / ".build"
    if os.path.lexists(root / "bootstrap.lock"):
        compiler, assembler = stage / "test/zincar1", stage / "test/zincar-as"
    else:
        compiler, assembler = (stage / (name + SUFFIX[target]) for name in ("zincar1", "zincar-as"))
    FROZEN["BOOT"]["publish_posix_install"](root, target, compiler, assembler)


def check_unchanged(before, root, target, message):
    if before != snapshot(root, target):
        raise ValueError(message)


def run_supervised(commands, timeout=1800):
    """Run independent POSIX test lanes in parallel, bounded by their roots."""
    active, started = {}, []
    begin = perf_counter()
    try:
        for name, (argv, cwd, log) in commands.items():
            with log.open("wb") as stream:
                proc = subprocess.Popen(argv, cwd=cwd, stdout=stream,
                                        stderr=subprocess.STDOUT, start_new_session=True)
            started.append(proc)
            active[proc] = (name, begin + timeout)
        while active:
            for proc, (name, deadline) in tuple(active.items()):
                status = proc.poll()
                if status is not None:
                    active.pop(proc)
                    if status:
                        raise RuntimeError(f"fast CI {name} lane failed (exit {status})")
                elif perf_counter() >= deadline:
                    raise TimeoutError(f"fast CI {name} lane exceeded its deadline")
            if active:
                sleep(0.05)
        return perf_counter() - begin
    finally:
        for proc in started:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
        if any(proc.poll() is None for proc in started):
            sleep(0.2)
        for proc in started:
            if proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
            try:
                proc.wait(timeout=15)
            except subprocess.TimeoutExpired:
                pass
        for _, (_, _, log) in commands.items():
            if log.exists():
                print(f"--- {log.name} ---", flush=True)
                print(log.read_text(errors="replace"), end="", flush=True)


def strict_command(root, jobs):
    command = [*PY, str(root / "bin/zincar"), "test", "-j", str(jobs), "--strict"]
    # The native protected-main producer tests the real cold CLI entry;
    # this lane already reconstructed and verified the exact current pair.
    # Do not repeat the empty-checkout root during this daily run.
    if not os.path.lexists(root / "bootstrap.lock"):
        return ["/usr/bin/env", "ZINCAR_CI_PREPARED_BUILD_ONLY=1", *command]
    return command


def strict(root, target, payload, jobs):
    materialize(root, target, payload)
    before = snapshot(root, target)
    # verify-current above already proved exact-HEAD convergence, token/function
    # witnesses and native policy gates without replaying frozen anchors. The
    # bootstrap seed/anchor chain is the layered cold proof on main, nightly, manual
    # runs and bootstrap-critical PRs, so the fast functional suite omits only
    # that redundant --trust replay.
    subprocess.run(strict_command(root, jobs), cwd=root, check=True)
    check_unchanged(before, root, target,
                    "strict tests rebuilt or changed a prepared current tool")


def installed(root, target, payload):
    prepare_installed(root, target, payload)
    before = snapshot(root, target)
    # The real arm64 contract runs the installed JIT acceptance and core
    # checks. Reuse one freshly prepared install relocation instead of
    # repeating bootstrap --install from source.
    subprocess.run([*PY, str(root / "tests/ci_source_install.py"),
                    "accept", target], cwd=root, check=True)
    check_unchanged(before, root, target,
                    "native install tests rebuilt or changed a prepared current tool")


def windows_fast(args, pair, expected):
    compiler, assembler = pair
    with tempfile.TemporaryDirectory(prefix="zincar-fast-pair-") as directory:
        prepared = Path(directory)
        compiler_path = prepared / "compiler.exe"
        assembler_path = prepared / "assembler.exe"
        compiler_path.write_bytes(compiler)
        assembler_path.write_bytes(assembler)
        subprocess.run([*PY, str(args.source_root / "tests/windows_install.py"),
                        "--prepared-pair", str(prepared)],
                       cwd=args.source_root, check=True)
        if compiler_path.read_bytes() != compiler or assembler_path.read_bytes() != assembler:
            raise ValueError("Windows fast acceptance changed the verified current pair")
    check_checkout(args.source_root, expected)


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--archive", required=True, type=Path)
    p.add_argument("--archive-sha256", required=True)
    p.add_argument("--manifest-sha256", required=True)
    p.add_argument("--strict-root", required=True, type=Path)
    p.add_argument("--source-root", type=Path,
                   help="clean exact-HEAD checkout used for source recipe staging")
    p.add_argument("--installed-root", type=Path)
    p.add_argument("--base-sha", default="")
    p.add_argument("--jobs", type=int, default=4)
    args = p.parse_args()
    target = FROZEN["BOOT"]["host_target"]()
    if target not in (*SUFFIX, WINDOWS):
        raise ValueError("fast proof requires a supported native CI host")
    if args.base_sha and (ROOT / ".git").exists():
        check_checkout(ROOT, args.base_sha)
    elif args.base_sha and os.environ.get("GITHUB_ACTIONS") == "true":
        raise ValueError("trusted-base verifier checkout is missing Git identity")
    if target == "macos-x86_64":
        native = runpy.run_path(str(ROOT / "tests/macho_intel_gate.py"))["native_intel"]
        if not native():
            raise ValueError("Intel fast proof is not valid under Rosetta")
    args.strict_root = args.strict_root.resolve(strict=True)
    args.source_root = (args.source_root or args.strict_root).resolve(strict=True)
    expected = os.environ.get("GITHUB_SHA") if os.environ.get("GITHUB_ACTIONS") == "true" \
        else revision(args.source_root)
    check_checkout(args.source_root, expected)
    if args.strict_root != args.source_root:
        check_checkout(args.strict_root, expected)
    if target != WINDOWS and args.installed_root is not None:
        args.installed_root = args.installed_root.resolve(strict=True)
        if args.installed_root == args.strict_root or args.installed_root == args.source_root:
            raise ValueError("installation proof needs an independent clean checkout")
        check_checkout(args.installed_root, expected)
    start = perf_counter()
    payload = baseline_inputs(args, target)
    if target == WINDOWS:
        print(f"FAST WINDOWS: rebuilt and verified exact-HEAD native tools once "
              f"({perf_counter()-start:.3f}s)", flush=True)
        windows_fast(args, payload, expected)
        print(f"FAST WINDOWS: {target}; current tools and installed acceptance passed "
              f"({perf_counter()-start:.3f}s)", flush=True)
        return
    print(f"FAST DAILY: rebuilt and verified current tools once ({perf_counter()-start:.3f}s)",
          flush=True)
    if args.installed_root is None:
        strict(args.strict_root, target, payload, args.jobs)
    else:
        materialize(args.strict_root, target, payload)
        prepare_installed(args.installed_root, target, payload)
        strict_before = snapshot(args.strict_root, target)
        installed_before = snapshot(args.installed_root, target)
        # The installation core is predominantly a serial subprocess lane;
        # reserve one worker for it rather than leaving half the strict pool
        # idle. Both independent checkouts still run their complete tests.
        strict_jobs = max(1, args.jobs - 1)
        print("note: bootstrap trust chain skipped on the fast path; verify-current proved "
              "exact-HEAD convergence and policy gates, and the cold layer keeps --trust",
              flush=True)
        lanes_start = perf_counter()
        with tempfile.TemporaryDirectory(prefix="zincar-fast-lanes-") as directory:
            logs = Path(directory)
            commands = {
                "strict": (strict_command(args.strict_root, strict_jobs),
                           args.strict_root, logs / "strict.log"),
                "installed": ([*PY, str(args.installed_root / "tests/ci_source_install.py"),
                               "accept", target], args.installed_root,
                              logs / "installed.log"),
            }
            run_supervised(commands)
        print(f"FAST DAILY: concurrent strict({strict_jobs}) + installed lanes "
              f"({perf_counter()-lanes_start:.3f}s)", flush=True)
        check_unchanged(strict_before, args.strict_root, target,
                        "strict tests rebuilt or changed a prepared current tool")
        check_unchanged(installed_before, args.installed_root, target,
                        "native install tests rebuilt or changed a prepared current tool")
    print(f"FAST DAILY: {target}; current tools unchanged ({perf_counter()-start:.3f}s)",
          flush=True)


if __name__ == "__main__":
    main()
