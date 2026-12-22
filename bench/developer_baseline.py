#!/usr/bin/env python3
"""Compare developer-facing timings with a verified executable and exact input."""
import argparse
from contextlib import nullcontext
import hashlib
import json
import os
from pathlib import Path
import platform
import runpy
import shutil
import signal
import statistics
import subprocess
import sys
import tempfile
from threading import Event, Timer
import time

# Reuse the existing source snapshot helper and real compiler workloads. Do not
# import timing/markers: those diagnose compiler stages, not process startup.
SUPPORT = runpy.run_path(str(Path(__file__).resolve().with_name("compile_baseline.py")))
ROOT, WORKLOADS, snapshot = (SUPPORT[name] for name in ("ROOT", "WORKLOADS", "snapshot"))

HOSTS = {
    ("Linux", "x86_64"): ("linux-x86_64", "", "--emit=elf-asm"),
    ("Darwin", "x86_64"): ("macos-x86_64", ".macos", "--emit=macho-intel-asm"),
    ("Darwin", "arm64"): ("macos-aarch64", ".aarch64", "--emit=asm"),
}
INPUT_TOOL = Path("bench/developer_input.zcr")
FIXTURE_NAMES = ("developer_startup.zcr", "developer_checksum.zcr")
PROBE_STDOUT = b"zincar-ready\n"
JIT_RECEIPT = {"linux-x86_64": "jit-linux-tools.json",
               "macos-x86_64": "jit-tools.macos-x86_64.json",
               "macos-aarch64": "jit-tools.json"}


def subprocess_env():
    return {key: value for key, value in os.environ.items()
            if key not in {"PYTHONPATH", "PYTHONHOME", "ZINCAR_MANIFEST", "ZINCAR_COLD_TIMING"}}


def inventory(cache):
    return {p.relative_to(cache).as_posix(): (p.stat().st_size, p.stat().st_mtime_ns)
            for p in cache.rglob("*") if p.is_file()}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def artifact(path):
    h = hashlib.sha256()
    size = 0
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(65536), b""):
            h.update(block)
            size += len(block)
    if not size:
        raise RuntimeError(f"empty artifact: {path.name}")
    return {"bytes": size, "sha256": h.hexdigest()}


def prepare_input(path, count, seed, fixture_checkout, *, timeout):
    # The generator and checksum oracle are outside the benchmark timing.
    # Keep signed seed magnitude conversion as a CLI adapter, not a
    # generator; arbitrary Python integer seeds still keep their old bytes.
    cli = fixture_checkout / "bin/zincar"
    with tempfile.TemporaryDirectory(prefix="zincar-input-tool-") as tmp:
        tool = Path(tmp) / "developer_input"
        subprocess.run([cli, "build", INPUT_TOOL, "--safe",
                        "--module-source", "lib/decimal.zcr", "-o", tool],
                       cwd=fixture_checkout, env=subprocess_env(), stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, check=True,
                       timeout=timeout)
        with path.open("wb") as output:
            subprocess.run([tool, str(count), format(abs(seed), "x")],
                           cwd=fixture_checkout, env=subprocess_env(), stdin=subprocess.DEVNULL,
                           stdout=output, check=True, timeout=timeout)
    size = 0
    h = hashlib.sha256()
    rolling = 0
    with path.open("rb") as src:
        for data in iter(lambda: src.read(65536), b""):
            h.update(data)
            size += len(data)
            for b in data:
                rolling = (rolling * 257 + b) % 1000000007
    if size != count:
        raise RuntimeError(f"fixture generator wrote {size} bytes, expected {count}")
    expected = f"{rolling:010d}\n".encode("ascii")
    return {"bytes": count, "seed": seed, "generator": "Python Random.getrandbits(8)",
            "sha256": h.hexdigest(), "rolling_checksum": rolling}, expected


def generator_checkout(checkout, work, *, timeout):
    # Historical --ref runs still use today's input recipe. If the selected
    # snapshot predates it, install the driver revision in a separate export;
    # never use or change the active checkout's installed toolchain.
    candidate = checkout / INPUT_TOOL
    if candidate.is_file() and candidate.read_bytes() == (ROOT / INPUT_TOOL).read_bytes():
        return checkout
    driver = work / "fixture-source"
    snapshot("HEAD", driver)
    shutil.copyfile(ROOT / INPUT_TOOL, driver / INPUT_TOOL)
    command([sys.executable, "-I", "-B", "tools/bootstrap.py", "--install"], driver, timeout=timeout)
    return driver


def command(argv, cwd, *, timeout):
    result = subprocess.run(argv, cwd=cwd, env=subprocess_env(), stdin=subprocess.DEVNULL,
                            capture_output=True, timeout=timeout)
    if result.returncode:
        text = (result.stdout + result.stderr)[-4000:].decode("utf-8", errors="replace")
        raise RuntimeError(f"{argv!r}: exit {result.returncode}\n{text}")
    return result


def observed_output(argv, cwd, *, data=None, timeout):
    # File-backed stdin/stderr avoid blocking on a full pipe before measuring
    # stdout. The watchdog bounds both first read and drain even for a hung
    # launcher/runner; kill its group so inherited write ends cannot strand
    # this reader. Stopwatch time includes process creation in both cases.
    with data.open("rb") if data else nullcontext(subprocess.DEVNULL) as src:
        with tempfile.TemporaryFile() as errors:
            started = time.perf_counter_ns()
            with subprocess.Popen(argv, cwd=cwd, env=subprocess_env(), stdin=src, stdout=subprocess.PIPE,
                                  stderr=errors, start_new_session=True) as child:
                expired = Event()

                def expire():
                    expired.set()
                    try:
                        os.killpg(child.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass

                timer = Timer(timeout, expire)
                timer.daemon = True
                timer.start()
                try:
                    first = child.stdout.read(1)
                    first_ns = time.perf_counter_ns() - started if first else None
                    # Only these small, exact stdout contracts are supported.
                    output = first + child.stdout.read(65536)
                    if len(output) > 65536:
                        expire()
                        raise RuntimeError(f"benchmark command produced unexpected large stdout: {argv!r}")
                    rc = child.wait()
                    total_ns = time.perf_counter_ns() - started
                finally:
                    timer.cancel()
                    timer.join()
            errors.seek(0)
            stderr = errors.read()
    if expired.is_set():
        raise RuntimeError(f"benchmark command timed out after {timeout}s: {argv!r}")
    if rc or stderr or first_ns is None:
        raise RuntimeError(f"benchmark command failed: {argv!r}; exit={rc}; stderr={stderr!r}")
    return first_ns, total_ns, output


def describe(samples):
    return {"median_ns": statistics.median(samples), "min_ns": min(samples),
            "max_ns": max(samples), "samples_ns": samples}


def bench(args, revision, work):
    target, suffix, native_emit = HOSTS[(platform.system(), platform.machine())]
    if args.backend == "llvm" and not shutil.which("clang"):
        raise RuntimeError("LLVM AOT benchmark requires clang in PATH")
    checkout = work / "source"
    snapshot(revision, checkout)
    cli = checkout / "bin/zincar"
    # Source-only setup is not a timed measurement. Does not use the active
    # working directory's tools, nor silently time a bootstrap on first run.
    command([sys.executable, "-I", "-B", "tools/bootstrap.py", "--install"],
            checkout, timeout=args.install_timeout)
    cache = checkout / ".build"
    compiler = cache / ("zincar1" + suffix)
    assembler = cache / ("zincar-as" + suffix)
    jit_receipt = None
    if args.jit:
        path = cache / JIT_RECEIPT[target]
        if not path.is_file():
            raise RuntimeError("no installed JIT receipt for this revision/host; use --no-jit")
        jit_receipt = artifact(path)
    run_root = work / "run"
    run_root.mkdir()
    for name in FIXTURE_NAMES:
        shutil.copyfile(ROOT / "bench" / name, run_root / name)
    startup, runtime_src = (run_root / name for name in FIXTURE_NAMES)
    payload = run_root / "benchmark-input.bin"
    fixture_checkout = generator_checkout(checkout, work, timeout=args.install_timeout)
    data, expected = prepare_input(payload, args.bytes, args.seed, fixture_checkout, timeout=args.timeout)
    exe = run_root / "baseline-program"
    zcr_flags = ["--safe", "--opt"] if args.opt else ["--safe"]
    backend_flags = ["--backend=" + args.backend]
    llvm_level = None
    if args.backend == "llvm":
        llvm_level = args.llvm_O if args.llvm_O is not None else ("2" if args.opt else "0")
        backend_flags.append("--llvm-O=" + llvm_level)
    target_arg = "--target=" + target
    command([cli, "build", "./" + runtime_src.name, target_arg, *zcr_flags, *backend_flags, "-o", exe],
            run_root, timeout=args.timeout)

    fixture = WORKLOADS.get(args.compile_workload)
    source = checkout / fixture[0] if fixture else runtime_src
    special = list(fixture[1]) if fixture else []
    emit = "--emit=llvm" if args.backend == "llvm" else native_emit
    # Gate output bytes after EVERY repetition, not just after preflight.
    # AOT runtime uses the same already-built artifact for every repetition.
    compiler_flags = ([*zcr_flags] if not fixture else
                      ["--opt"] if args.opt else [])
    # Stable relative source spellings keep the fresh temp directory name out
    # of checked source-location diagnostics and generated artifact hashes.
    compile_arg = fixture[0] if fixture else os.path.relpath(runtime_src, checkout)
    compiler_argv = [compiler, compile_arg, target_arg, "--stdlib-root=" + str(checkout / "lib"),
                     emit, *compiler_flags, *special]
    dump = work / "compiler-output"
    labels = ["launcher_help", "compiler_emit", "native_runtime"]
    if args.jit:
        labels.insert(1, "script_jit")
    results = {label: {"total": [], "first": []} for label in labels}
    receipts = {}
    cache_before = inventory(cache)

    def same(name, value):
        if receipts.setdefault(name, value) != value:
            raise RuntimeError(f"{name} differed across repetitions")

    for iteration in range(-args.warmup, args.runs):
        # Rotate order to avoid always running a case next to the same phase.
        offset = iteration % len(labels)
        order = labels[offset:] + labels[:offset]
        for label in order:
            if label == "compiler_emit":
                with dump.open("wb") as out:
                    started = time.perf_counter_ns()
                    p = subprocess.run(compiler_argv, cwd=checkout, env=subprocess_env(),
                                       stdout=out, stderr=subprocess.PIPE,
                                       stdin=subprocess.DEVNULL, timeout=args.timeout)
                    elapsed = time.perf_counter_ns() - started
                if p.returncode or p.stderr:
                    raise RuntimeError(f"direct compiler failed: {p.returncode}; stderr={p.stderr!r}")
                same(label, artifact(dump))
                first = None
            else:
                if label == "launcher_help":
                    argv = [cli, "--help"]
                elif label == "script_jit":
                    argv = [cli, "run", "./" + startup.name, *zcr_flags]
                else:
                    argv = [exe]
                first, elapsed, output = observed_output(argv, run_root,
                    data=payload if label == "native_runtime" else None, timeout=args.timeout)
                if label == "launcher_help":
                    if not output.startswith(b"usage: zincar "):
                        raise RuntimeError("launcher did not print Zincar usage")
                elif output != (PROBE_STDOUT if label == "script_jit" else expected):
                    raise RuntimeError(f"{label} did not produce its independent reference output")
                same(label, {"bytes": len(output), "sha256": digest(output)})
            if iteration >= 0:
                results[label]["total"].append(elapsed)
                if first is not None:
                    results[label]["first"].append(first)

    if inventory(cache) != cache_before:
        raise RuntimeError("timed commands changed installed tool/cache files")
    python3 = shutil.which("python3")
    if not python3:
        raise RuntimeError("public launcher requires python3 in PATH")
    launcher_python = command([python3, "--version"], checkout, timeout=args.timeout)
    compiler_identity = {"sha256": artifact(compiler)["sha256"],
                         "assembler_sha256": artifact(assembler)["sha256"],
                         "jit_receipt": jit_receipt,
                         "launcher_python_version": (launcher_python.stdout + launcher_python.stderr).decode().strip()}
    if (checkout / "bootstrap.lock").is_file():
        compiler_identity["bootstrap_lock_sha256"] = artifact(checkout / "bootstrap.lock")["sha256"]
    else:
        manifest = command(["sh", "tools/bootstrap.sh", "--manifest-only"], checkout,
                           timeout=args.timeout).stdout
        if not manifest:
            raise RuntimeError("empty native source manifest")
        compiler_identity["bootstrap_source_manifest_sha256"] = digest(manifest)
    if args.backend == "llvm":
        compiler_identity["clang_version"] = command(["clang", "--version"], checkout,
                                                      timeout=args.timeout).stdout.decode().strip()
    return {
        "revision": revision, "host": {"system": platform.system(), "machine": platform.machine(),
            "release": platform.release(), "python": platform.python_version(), "cpu_count": os.cpu_count()},
        "target": target, "compiler": compiler_identity,
        "controls": {"runs": args.runs, "warmup": args.warmup, "aot_backend": args.backend,
                     "runtime_zincar_flags": zcr_flags, "llvm_O": llvm_level,
                     "jit_backend": "native" if args.jit else None},
        "input": data,
        "compile": {"workload": args.compile_workload,
                    "source": fixture[0] if fixture else runtime_src.name,
                    "source_sha256": artifact(source)["sha256"], "emit": emit,
                    "flags": [target_arg, *compiler_flags, *special]},
        "fixtures": {name: artifact(run_root / name) for name in FIXTURE_NAMES},
        "runtime_executable": artifact(exe),
        "measurements": {label: {
            "total": describe(result["total"]),
            "first_stdout_byte": describe(result["first"]) if result["first"] else None,
            "verified_output": receipts[label],
        } for label, result in results.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--ref", default="HEAD", help="committed compiler/stdlib source to benchmark")
    parser.add_argument("--runs", type=int, default=9)
    parser.add_argument("--warmup", type=int, default=2)
    parser.add_argument("--bytes", type=int, default=1048576, help="checksum input size (may be zero)")
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--backend", choices=("native", "llvm"), default="native",
                        help="AOT backend only; script JIT always uses native")
    parser.add_argument("--llvm-O", choices=("0", "1", "2", "3", "s", "z"),
                        help="external LLVM optimisation level for the ahead-of-time executable only")
    parser.add_argument("--opt", action="store_true", help="enable Zincar IR optimisation")
    parser.add_argument("--no-jit", dest="jit", action="store_false")
    parser.add_argument("--compile-workload", choices=("kernel", *WORKLOADS), default="self")
    parser.add_argument("--timeout", type=int, default=120, help="maximum seconds per subprocess")
    parser.add_argument("--install-timeout", type=int, default=900, help="maximum setup seconds")
    args = parser.parse_args()
    if args.runs < 1 or args.warmup < 0 or args.bytes < 0 or args.timeout < 1 or args.install_timeout < 1:
        parser.error("runs/timeouts must be positive; warmup and bytes must be nonnegative")
    if args.llvm_O is not None and args.backend != "llvm":
        parser.error("--llvm-O requires --backend llvm")
    if (platform.system(), platform.machine()) not in HOSTS:
        parser.error("this baseline runner currently supports native Linux x86-64 or macOS")
    revision = command(["git", "rev-parse", "--verify", "--end-of-options", args.ref + "^{commit}"],
                       ROOT, timeout=args.timeout).stdout.decode("ascii").strip()
    with tempfile.TemporaryDirectory(prefix="zincar-developer-baseline-") as temp:
        report = bench(args, revision, Path(temp))
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OSError, RuntimeError, subprocess.SubprocessError) as error:
        sys.exit(f"developer baseline: {error}")
