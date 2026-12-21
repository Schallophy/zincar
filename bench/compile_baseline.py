#!/usr/bin/env python3
"""Reproduce the Zincar native compiler baseline from a clean Git snapshot."""
import argparse
import hashlib
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import subprocess
import sys
import tempfile
import time


ROOT = Path(__file__).resolve().parents[1]
HOSTS = {("Darwin", "arm64"): ("macos-aarch64", ".aarch64", "--emit=asm"),
         ("Linux", "x86_64"): ("linux-x86_64", "", "--emit=elf-asm")}
WORKLOADS = {
    "self": ("compiler/main.zcr", ("--raw", "--stack=compiler")),
    "zjq": ("experiments/real-project/zjq.zcr", ("--raw",)),
}
MARKERS = {
    "compiler/main.zcr": (
        ("    ld_init(l, alloc(LD_ARENA));", "load_begin"),
        ("    let text = get64(l + 0);", "load_end"),
        ("    if (do_opt) {", "opt_begin"),
        ("    if (do_ir) {\n        print_module(h);", "opt_end"),
    ),
    "compiler/codegen.zcr": (
        ("    let lh = alloc(128);", "lex_begin"),
        ("    let p = alloc(80);", "lex_end"),
        ("    let g = alloc(272);", "parse_end"),
        ("    // Measure on the real lowering path", "lower_end"),
    ),
}
MARK = b"ZCR_PHASE:"
RSS = re.compile(rb"(?m)(?:^\s*(\d+)\s+maximum resident set size\s*$|^ZCR_RSS_KIB:(\d+)\s*$)")


def invoke(argv, cwd, **kwargs):
    result = subprocess.run(argv, cwd=cwd, check=False, **kwargs)
    if result.returncode:
        detail = result.stderr or ""
        if isinstance(detail, bytes):
            detail = detail.decode("utf-8", errors="replace")
        raise RuntimeError(f"{argv!r}: exit {result.returncode}\n{detail}")
    return result


def timed(argv, cwd, output=None, rss=False):
    # Measure time without the wrapper; collect RSS in a separate representative run.
    if rss:
        # GNU time's %M is KiB; macOS BSD time -l reports bytes.
        argv = (["/usr/bin/time", "-l"] if platform.system() == "Darwin"
                else ["/usr/bin/time", "-f", "ZCR_RSS_KIB:%M"]) + list(argv)
    with output.open("wb") if output else open(os.devnull, "wb") as dest:
        start = time.perf_counter_ns()
        result = invoke(argv, cwd, stdout=dest, stderr=subprocess.PIPE)
        ms = (time.perf_counter_ns() - start) / 1e6
    if not rss:
        return ms
    peaks = RSS.findall(result.stderr)
    if len(peaks) != 1:
        raise RuntimeError("Expected exactly one peak RSS from /usr/bin/time")
    b, kib = peaks[0]
    return (int(b) / 1024 if b else int(kib)) / 1024


def summary(label, samples, rss=None):
    lo, hi = min(samples), max(samples)
    peak = "" if rss is None else f", RSS {rss:.2f} MiB (one separate run)"
    print(f"{label:31} median {statistics.median(samples):8.3f} ms"
          f"  [{lo:.3f}, {hi:.3f}] n={len(samples)}{peak}", flush=True)


def snapshot(ref, dest):
    """Archive only tracked source, never checkout-local bins or caches."""
    dest.mkdir()
    with tempfile.TemporaryFile() as archive:
        invoke(["git", "archive", ref], ROOT, stdout=archive, stderr=subprocess.PIPE)
        archive.seek(0)
        invoke(["tar", "-xf", "-", "-C", dest], ROOT, stdin=archive, stderr=subprocess.PIPE)
    for cache in (".build", ".cache"):
        if (dest / cache).exists():
            raise RuntimeError(f"Snapshot unexpectedly contains {cache}")


def instrument(src):
    def before(text, needle, marker):
        if text.count(needle) != 1:
            raise RuntimeError(f"Instrumentation point is missing or ambiguous: {needle}")
        return text.replace(needle, f'    zcr_eprint("ZCR_PHASE:{marker}\\n");\n' + needle, 1)

    for rel, points in MARKERS.items():
        path = src / rel
        code = path.read_text(encoding="utf-8")
        for needle, label in points:
            if needle not in code:
                needle = {
                    "    let p = alloc(80);": "    let p = alloc(AST_CONTEXT_BYTES);",
                    "    let g = alloc(272);": "    let g = alloc(CODEGEN_STATE_BYTES);",
                }.get(needle, needle)
            code = before(code, needle, label)
        if rel == "compiler/main.zcr":
            needle = "    return 0;\n}"
            head, sep, tail = code.rpartition(needle)
            if not sep or tail.strip():
                raise RuntimeError("Cannot identify the final emit marker")
            code = head + '    zcr_eprint("ZCR_PHASE:emit_end\\n");\n' + sep + tail
        path.write_text(code, encoding="utf-8")


def profiled(argv, cwd, output):
    expected = ["load_begin", "load_end", "lex_begin", "lex_end", "parse_end",
                "lower_end", "opt_begin", "opt_end", "emit_end"]
    markers, other = {}, []
    with output.open("wb") as out, subprocess.Popen(argv, cwd=cwd, stdout=out,
                                                   stderr=subprocess.PIPE) as child:
        for line in iter(child.stderr.readline, b""):
            stamp = time.perf_counter_ns()
            if line.startswith(MARK):
                key = line[len(MARK):].decode("ascii").strip()
                if key in markers:
                    raise RuntimeError(f"duplicate phase marker {key}")
                markers[key] = stamp
            else:
                other.append(line)
        if child.wait() or list(markers) != expected or other:
            raise RuntimeError(f"bad profile: {list(markers)}; stderr={b''.join(other)!r}")
    pairs = [
        ("load + include/import scan", "load_begin", "load_end"),
        ("lex", "lex_begin", "lex_end"),
        ("resolve modules + parse", "lex_end", "parse_end"),
        ("AST to IR setup + lowering", "parse_end", "lower_end"),
        ("IR optimizer", "opt_begin", "opt_end"),
        ("native emit + assembly text I/O", "opt_end", "emit_end"),
    ]
    return {name: (markers[end] - markers[start]) / 1e6 for name, start, end in pairs}


def verify_artifact(path, name, cwd, target):
    kwargs = {"stdout": subprocess.PIPE, "stderr": subprocess.PIPE}
    if name == "self":
        result = invoke([path, "examples/hello.zcr", f"--target={target}", "--emit=ir"], cwd, **kwargs)
        if b"fn main" not in result.stdout:
            raise RuntimeError("self-built compiler did not lower hello to IR")
    else:
        result = invoke([path, "-c", "-q", ".n", "-"], cwd, input=b'{"n":42}\n', **kwargs)
        if result.stdout != b"42\n":
            raise RuntimeError("zjq output differs from expected query")
    data = path.read_bytes()
    print(f"  artifact {len(data):,} B SHA-256 {hashlib.sha256(data).hexdigest()[:16]}", flush=True)


def live_main_args(snapshot_root):
    if not (snapshot_root / "compiler/main.modules").is_file():
        return []
    policy = snapshot_root / "tools/tool_policy.py"
    result = invoke([sys.executable, "-I", "-B", policy, "--live-main-module-args"],
                    snapshot_root, stdout=subprocess.PIPE)
    return result.stdout.decode("ascii").splitlines()


def workload_module_args(snapshot_root, source):
    if source == "compiler/main.zcr":
        return live_main_args(snapshot_root)
    if source == "experiments/real-project/zjq.zcr":
        path = snapshot_root / source
        if path.is_file() and b"use jsonparse" in path.read_bytes():
            return ["--module-source=experiments/real-project/jsonparse.zcr",
                    "--module-source=experiments/real-project/jsonchars.zcr"]
    return []


def baseline(opts, temp, ref, target, suffix, emit):
    # Clone/copy time is outside the measured subprocess. "Cold" refers to tool
    # artifacts, not OS page-cache state, which this script does not try to control.
    src = temp / "src"
    snapshot(ref, src)
    driver = src / "bin/zincar"
    out = temp / "app"
    opts_flags = ("--opt",) if opts.opt else ()
    cold_modes = ("source bootstrap", "real CLI") if opts.cold_runs else ()
    for mode in cold_modes:
        samples, rss = [], None
        for i in range(opts.cold_runs + int(opts.rss)):
            cold = temp / "cold"
            shutil.copytree(src, cold)
            if mode == "source bootstrap":
                cmd = [sys.executable, cold / "tools/bootstrap.py", "--cold"]
            else:
                file, flags = WORKLOADS["zjq"]
                cmd = [cold / "bin/zincar", "build", file, *flags, *opts_flags,
                       *workload_module_args(src, file), "-o", cold / "zjq"]
            if i < opts.cold_runs:
                samples.append(timed(cmd, cold))
            else:
                rss = timed(cmd, cold, rss=True)
            shutil.rmtree(cold)
        if samples:
            summary(f"cold {mode}", samples, rss)

    file, flags = WORKLOADS["zjq"]
    timed([driver, "build", file, *flags, *opts_flags, *workload_module_args(src, file), "-o", out], src)
    cc = src / f".build/zincar1{suffix}"
    assembler = src / f".build/zincar-as{suffix}"
    target_arg = f"--target={target}"
    if not opts.no_phases:
        probe = temp / "probe"
        snapshot(ref, probe)
        instrument(probe)
        probe_text = temp / "probe.s"
        probe_cc = temp / "probe-cc"
        # Match the installed compiler's producer, optimization and stack profile.
        base = src / f".build/zincar1.base{suffix}"
        timed([base, "compiler/main.zcr", target_arg, "--stack=compiler", "--opt",
               *live_main_args(probe)],
              probe, probe_text)
        timed([assembler, probe_text, target_arg], src, probe_cc)
        probe_cc.chmod(0o755)

    for name, (file, flags) in WORKLOADS.items():
        print(f"\n{name}: {file}", flush=True)
        app = temp / name
        text, artifact = temp / f"{name}.s", temp / f"{name}.direct"
        module_args = workload_module_args(src, file)
        fresh_cmd = [driver, "build", file, *flags, *opts_flags, *module_args, "-o", app]
        # Raw is the direct compiler default, not a flag it accepts.
        cc_flags = [flag for flag in flags if flag != "--raw"]
        emit_cmd = [cc, file, target_arg, emit, *cc_flags, *opts_flags, *module_args]
        as_cmd = [assembler, text, target_arg]
        timed(fresh_cmd, src)
        warm, cache = [], []
        for _ in range(opts.runs):
            app.unlink()
            warm.append(timed(fresh_cmd, src))
            if not module_args:
                before = app.stat()
                cache.append(timed(fresh_cmd, src))
                after = app.stat()
                if (before.st_ino, before.st_mtime_ns) != (after.st_ino, after.st_mtime_ns):
                    raise RuntimeError("cache hit unexpectedly rebuilt the output")
        peak = None
        if opts.rss:
            app.unlink()
            peak = timed(fresh_cmd, src, rss=True)
        summary("warm CLI, forced build", warm, peak)
        if cache:
            summary("warm CLI, cache hit", cache, timed(fresh_cmd, src, rss=True) if opts.rss else None)
        else:
            print("  warm CLI cache hit: not applicable with explicit module sources")
        timed(emit_cmd, src, text)
        timed(as_cmd, src, artifact)
        summary("direct compiler + output", [timed(emit_cmd, src, text) for _ in range(opts.runs)],
                timed(emit_cmd, src, text, rss=True) if opts.rss else None)
        summary("direct assembler + output", [timed(as_cmd, src, artifact) for _ in range(opts.runs)],
                timed(as_cmd, src, artifact, rss=True) if opts.rss else None)
        if app.read_bytes() != artifact.read_bytes():
            raise RuntimeError("direct path and real CLI produced different executables")
        verify_artifact(app, name, src, target)
        if not opts.no_phases:
            observed = {}
            profile_text = temp / "observed.s"
            profile_cmd = [probe_cc, *emit_cmd[1:]]
            for _ in range(opts.runs):
                for key, val in profiled(profile_cmd, src, profile_text).items():
                    observed.setdefault(key, []).append(val)
                if profile_text.read_bytes() != text.read_bytes():
                    raise RuntimeError("instrumented compiler changed emitted assembly")
            for key, values in observed.items():
                summary(f"phase {key}", values)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("--ref", default="HEAD", help="benchmark committed files at this Git ref")
    cli.add_argument("--runs", type=int, default=9, help="samples per warm path (default 9)")
    cli.add_argument("--cold-runs", type=int, default=3, help="samples per cold path (0 skips)")
    cli.add_argument("--opt", action="store_true", help="benchmark --opt instead of default emission")
    cli.add_argument("--no-phases", action="store_true", help="skip temporary source instrumentation")
    cli.add_argument("--no-rss", dest="rss", action="store_false", help="skip /usr/bin/time RSS")
    opts = cli.parse_args()
    if opts.runs < 1 or opts.cold_runs < 0:
        cli.error("--runs must be positive and --cold-runs nonnegative")
    if opts.rss and not Path("/usr/bin/time").is_file():
        cli.error("missing /usr/bin/time; use --no-rss")
    host = (platform.system(), platform.machine())
    if host not in HOSTS:
        cli.error("requires native macOS arm64 or Linux x86-64")
    ref = invoke(["git", "rev-parse", "--verify", opts.ref + "^{commit}"], ROOT,
                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True).stdout.strip()
    target, suffix, emit = HOSTS[host]
    print(f"rev={ref}  target={target}  emit={emit}  opt={opts.opt}"
          f"  host={platform.release()}  python={platform.python_version()}", flush=True)
    with tempfile.TemporaryDirectory(prefix="zincar-compile-baseline-") as work:
        baseline(opts, Path(work), ref, target, suffix, emit)


if __name__ == "__main__":
    main()
