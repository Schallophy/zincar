#!/usr/bin/env python3
"""Supervised local-source A/B only: no publishing, cache service or downloaded tools."""
import argparse
from pathlib import Path
import hashlib
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
from time import perf_counter
import unittest

ROOT = Path(__file__).resolve().parents[1]
SNAP = runpy.run_path(str(ROOT / "tools/ci_main_snapshot.py"))
ANCHOR = runpy.run_path(str(ROOT / "tools/anchor_artifact.py"))
BOOT = runpy.run_path(str(ROOT / "tools/bootstrap.py"))
PY = [sys.executable, "-I", "-B"]
TARGETS = {"linux-x86_64", "macos-aarch64", "windows-x86_64"}
WITNESS = " [ci exact-current compiler witness]"


def run(argv, cwd, *, env=None, timeout=900):
    subprocess.run(argv, cwd=cwd, env=env, timeout=timeout, check=True)


def timed(target, route, arm, phase, task):
    start = perf_counter()
    answer = task()
    print(f"SNAPSHOT AB target={target} route={route} arm={arm} phase={phase} "
          f"seconds={perf_counter() - start:.3f}", flush=True)
    return answer


def git(path, *argv):
    env = {**os.environ, "GIT_AUTHOR_DATE": "2000-01-01T00:00:00+0000",
           "GIT_COMMITTER_DATE": "2000-01-01T00:00:00+0000"}
    return subprocess.check_output(
        ["git", "-C", str(path), "-c", "user.name=Snapshot fixture",
         "-c", "user.email=snapshot@example.invalid", "-c", "commit.gpgsign=false",
         "-c", "core.autocrlf=false", *argv], timeout=80, env=env).decode("ascii").strip()


def make_merge(base_checkout, source, base, route):
    run(["git", "clone", "--quiet", "--no-checkout", "--shared", base_checkout, source],
        base_checkout, timeout=120)
    git(source, "switch", "--detach", base)
    if route == "direct":
        file = source / "docs/ci-phases.md"
        file.write_bytes(file.read_bytes() + b"\n<!-- supervised snapshot direct fixture -->\n")
    else:
        file = source / "compiler/main.zcr"
        before = b"Example: ./zincar1 examples/fib.zcr > fib.cas"
        data = file.read_bytes()
        if data.count(before) != 1:
            raise ValueError("compiler help witness changed; update the supervised fixture explicitly")
        file.write_bytes(data.replace(before, before + WITNESS.encode("ascii")))
    git(source, "commit", "-qam", f"test: supervised snapshot {route} fixture")
    head = git(source, "rev-parse", "HEAD")
    git(source, "switch", "--detach", base)
    git(source, "merge", "--quiet", "--no-ff", head, "-m", f"test: supervised {route} comparison")
    merge = git(source, "rev-parse", "HEAD")
    if SNAP["decision"](source, base, head, merge) != route:
        raise ValueError("supervised comparison did not take its designated route")
    if SNAP["decision"](source, base, head, merge, full=True) != "full":
        raise ValueError("forced-full trigger did not override the prototype route")
    return merge


def copy_source(source, dest):
    shutil.copytree(source, dest, symlinks=True,
                    ignore=shutil.ignore_patterns(".git", ".build", ".cache", "__pycache__"))
    return dest


def load_pair(folder, *, runner=False):
    names = ("compiler", "assembler", "runner") if runner else ("compiler", "assembler")
    return {name: (folder / name).read_bytes() for name in names}


def audit_receipt(directory, target, merge, pair, *, windows_contract=False):
    folder = directory / (target + "-" + merge)
    folder.mkdir(exist_ok=False)
    value = {"target": target, "merge": merge, "role": "windows-current-three-tools" if windows_contract else "anchored-current-pair",
             "tools": {name: hashlib.sha256(blob).hexdigest() for name, blob in sorted(pair.items())}}
    for name, blob in pair.items():
        (folder / name).write_bytes(blob)
    (folder / "receipt.json").write_text(json.dumps(value, sort_keys=True) + "\n", encoding="ascii")
    print("SNAPSHOT AB RECEIPT " + json.dumps(value, sort_keys=True), flush=True)
    return folder


def verified_receipt(folder, target, expected_merge, *, windows_contract=False):
    role = "windows-current-three-tools" if windows_contract else "anchored-current-pair"
    if windows_contract and target != "windows-x86_64":
        raise ValueError("three-tool receipt only supports native Windows x64")
    data = json.loads((folder / "receipt.json").read_text(encoding="ascii"))
    if (not isinstance(data, dict) or set(data) != {"target", "merge", "role", "tools"}
            or data["target"] != target or data["merge"] != expected_merge
            or not isinstance(expected_merge, str) or not SNAP["SHA"].fullmatch(expected_merge)
            or folder.name != target + "-" + expected_merge
            or data["role"] != role):
        raise ValueError("wrong source, host, or role in the same-run receipt namespace")
    pair = load_pair(folder, runner=windows_contract)
    if {name: hashlib.sha256(raw).hexdigest() for name, raw in pair.items()} != data["tools"]:
        raise ValueError("same-run compiler or assembler receipt changed before consumption")
    return pair


def synthetic_oracles(tested, lane, target, merge, cold):
    # The one deliberate help string changes exactly three source-derived
    # snapshots in POSIX suites, plus Linux's self-image hash. Derive only
    # those from independent cold products before measuring either arm.
    known = {"lex/tokens/main.zcr.tokens", "loader/flat/main.zcr.sha256",
             "parse/ast/main.zcr.ast.sha256"}
    oracle = copy_source(tested, lane / "cold-fixture-oracle")
    receipt_dir = lane / "cold-oracle-receipts"
    receipt_dir.mkdir()
    receipt = audit_receipt(receipt_dir, target, merge, load_pair(cold))
    prime_strict(oracle, target, receipt, merge)
    goldens = oracle / "tests/golden"

    def snapshot():
        return {path.relative_to(goldens).as_posix(): path.read_bytes()
                for path in goldens.rglob("*") if path.is_file()}

    before = snapshot()
    run(["./bin/zincar", "test", "-j", "4", "--strict", "--update",
         "lex", "loader", "parse"], oracle)
    after = snapshot()
    changed = {p for p in before.keys() | after.keys() if before.get(p) != after.get(p)}
    if changed != known:
        raise ValueError(f"synthetic fixture changed unexpected golden set: {sorted(changed)}")
    result = {p: after[p] for p in sorted(known)}
    if target == "linux-x86_64":
        golden = "zincaras/x86_64/elf/main.sha256"
        expected = (hashlib.sha256((cold / "compiler").read_bytes()).hexdigest() + "\n").encode("ascii")
        if golden not in before or before[golden] == expected:
            raise ValueError("expected one changed live Linux compiler image oracle")
        result[golden] = expected
    print("SNAPSHOT AB synthetic independently cold golden set: " + ", ".join(sorted(result)), flush=True)
    return result


def strict_input(tested, destination, goldens):
    source = copy_source(tested, destination)
    for path, data in goldens.items():
        (source / "tests/golden" / path).write_bytes(data)
    return source


def current_candidate(source, target, route, seed, expected_witness):
    with tempfile.TemporaryDirectory(prefix="zincar-cold-") as tmp:
        work = Path(tmp).resolve()
        ANCHOR["stage"](work, target, source)
        compiler, assembler = SNAP["pair_in"](work, target, seed)
        with ANCHOR["isolated_process"](work, target):
            if route == "direct":
                result = seed
            elif target == "windows-x86_64":
                win = runpy.run_path(str(work / "tools/windows_cold.py"))
                win["native"]((compiler, assembler), False)
                result = {name: (work / "bin" / filename).read_bytes()
                          for name, filename in (("compiler", "zincar1.exe"), ("assembler", "zincar-as.exe"))}
            else:
                result = SNAP["freshly_build"](work, target, compiler, assembler)
            compiler, assembler = SNAP["pair_in"](work, target, result)
            # This proves the actual CLI of the rebuilt tool, not just a byte marker.
            reported = subprocess.run([compiler], cwd=work, capture_output=True, timeout=30)
            if WITNESS.encode("ascii") in reported.stderr and not expected_witness:
                raise ValueError("direct route unexpectedly used a changed compiler")
            if expected_witness and WITNESS.encode("ascii") not in reported.stderr:
                raise ValueError("rebuild failed to exercise the changed compiler CLI")
            if target != "windows-x86_64":
                SNAP["probe"](work, target, compiler, assembler)
    return result


def executable(path, data):
    path.write_bytes(data)
    path.chmod(0o755)


def windows_runner(source, *, exact_source=False):
    with tempfile.TemporaryDirectory(prefix="zincar-snapshot-jit-") as tmp:
        work = Path(tmp).resolve(strict=True)
        (work / "bin").mkdir()
        (work / "tools").mkdir()
        shutil.copy2(source / "tools/jit_windows.c", work / "tools/jit_windows.c")
        bootstrap = runpy.run_path(str(source / "tools/bootstrap.py")) if exact_source else BOOT
        return bootstrap["build_windows_jit"](work)


def install_pair(source, target, receipt, merge, *, windows_contract=False):
    pair = verified_receipt(receipt, target, merge, windows_contract=windows_contract)
    if target == "windows-x86_64":
        # As in windows_bootstrap, resolve the clean source root before
        # deriving the cache path. A runner TEMP can use an 8.3 spelling.
        # Do not resolve the cache itself: its reparse guard stays intact.
        source = source.resolve(strict=True)
    cache = source / ".build"
    if cache.exists():
        raise ValueError("installation candidate must start without a cache")
    if target == "windows-x86_64":
        runner = pair["runner"] if windows_contract else windows_runner(source)
        # Same production publisher, pointer and generation content checks.
        generation = BOOT["publish_windows"](cache / "windows-x86_64", pair["compiler"], pair["assembler"], runner)
        if ((generation / "zincar1.exe").read_bytes() != pair["compiler"]
                or (generation / "zincar-as.exe").read_bytes() != pair["assembler"]
                or (generation / "zincar-jit.exe").read_bytes() != runner):
            raise ValueError("Windows publisher did not install the exact receipt")
    else:
        cache.mkdir()
        cli = runpy.run_path(str(source / "bin/zincar"))
        tools = cli["Tools"](target, "auto")
        compiler, assembler = Path(tools.c1), Path(tools.asm)
        # The ordinary source installer first builds its driver, leaving a
        # current base pair and tiny seed products. Publish these distinct
        # roles too; otherwise a first --native build from an unrelated
        # directory can try to reconstruct the base relative to that cwd.
        executable(Path(tools.base), pair["compiler"])
        executable(compiler, pair["compiler"])
        executable(assembler, pair["assembler"])
        tools.set_origin(tools.base, tools.anchor_label())
        tools.set_origin(tools.asm, tools.anchor_label())
        working = Path.cwd()
        os.chdir(source)
        try:
            tools.ensure_seed()
        finally:
            os.chdir(working)
        if (cache / "anchor").exists():
            raise ValueError("receipt installation reconstructed the historical anchor chain")
        if target == "macos-aarch64":
            BOOT["install_jit_tools"](source, target, compiler, assembler)
        else:
            runpy.run_path(str(source / "tools/jit_linux.py"))["write_manifest"](source, cache)


def installed(source, target, receipt=None, merge=None, *, windows_lane="full"):
    override = (lambda path: install_pair(path, target, receipt, merge,
                                          windows_contract=windows_lane != "full")) if receipt is not None else None
    if target == "windows-x86_64":
        window = runpy.run_path(str(ROOT / "tests/windows_install.py"))
        class Publication(window["Publication"]):
            source_root = source
            contract_lane = windows_lane

            def first_install(self, path, command):
                if override:
                    override(path)
                else:
                    super().first_install(path, command)
        # Keep portable publication and selector tests as well as actual native recovery.
        cases = ((window["ToolHandoff"], window["CorePaths"], Publication) if windows_lane != "native"
                 else (Publication,))
        suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(cls)
                                   for cls in cases)
        old = os.environ.get("ZINCAR_TEST_COFF")
        try:
            os.environ["ZINCAR_TEST_COFF"] = "1"
            result = unittest.TextTestRunner(verbosity=2).run(suite)
            if not result.wasSuccessful():
                raise ValueError("installed Windows publication/CLI/JIT/core/COFF/recovery failed")
        finally:
            if old is None:
                os.environ.pop("ZINCAR_TEST_COFF", None)
            else:
                os.environ["ZINCAR_TEST_COFF"] = old
    elif target == "macos-aarch64":
        runpy.run_path(str(ROOT / "tests/jit.py"))["exercise_checkout"](
            with_core=True, source_root=source, installer=override)
    else:
        if override:
            override(source)
        else:
            run([*PY, "tools/bootstrap.py", "--install"], source)
        cache = source / ".build"
        run([*PY, ROOT / "tests/jit_linux.py", "--installed-root", source], source)
        runpy.run_path(str(ROOT / "tests/assembler_stdin.py"))["exercise"](cache / "zincar-as", cwd=source)
        runpy.run_path(str(ROOT / "tests/core_acceptance.py"))["run_core"](
            source, [source / "bin/zincar"], compiler=cache / "zincar1")
    print("SNAPSHOT AB INSTALLED CONTRACT PASS: real launcher, native core, JIT and publication/recovery as applicable",
          flush=True)


def prime_strict(source, target, receipt, merge):
    pair = verified_receipt(receipt, target, merge)
    cli = runpy.run_path(str(source / "bin/zincar"))
    tools = cli["Tools"](target, "auto")
    cache = source / ".build"
    cache.mkdir()
    executable(Path(tools.base), pair["compiler"])
    executable(Path(tools.asm), pair["assembler"])
    tools.set_origin(tools.base, tools.anchor_label())
    tools.set_origin(tools.asm, tools.anchor_label())
    old = Path.cwd()
    os.chdir(source)
    try:
        tools.ensure_tools()
        test = cache / "test"
        test.mkdir()
        executable(test / "zincar1", pair["compiler"])
        executable(test / "zincar-as", pair["assembler"])
        cas = test / "snapshot-asmprint.s"
        with cas.open("wb") as out:
            subprocess.run([test / "zincar1", "compiler/asmprint.zcr",
                            "--target=" + target, runpy.run_path(str(source / "tools/tool_policy.py"))["COMPILER_STACK"]],
                           cwd=source, stdout=out, check=True, timeout=120)
        if tools.assemble_by(str(test / "zincar-as"), str(cas), str(test / "zincar-be")) != 0:
            raise ValueError("could not rebuild the exact current strict assembler printer")
        cas.unlink()
    finally:
        os.chdir(old)
    if (cache / "anchor").exists():
        raise ValueError("strict receipt setup replayed frozen history")


def strict(source, target, receipt=None, merge=None):
    if receipt is not None:
        prime_strict(source, target, receipt, merge)
    command = ["./bin/zincar", "test", "-j", "4", "--strict"]
    if receipt is None:
        command.append("--trust")
    run(command, source)
    if receipt is not None and (source / ".build/anchor").exists():
        raise ValueError("strict receipt silently replayed frozen history")
    print("SNAPSHOT AB STRICT SEMANTIC PASS: full strict suite, no --fast or cache pass "
          "(independent trust suites retained in cold comparator)", flush=True)


def windows_worker(argv):
    if sys.platform != "win32" or BOOT["host_target"]() != "windows-x86_64":
        raise ValueError("Windows worker requires a native Windows x64 host")
    if sys.stdin.buffer.readline(5) != b"RUN\n":
        raise ValueError("Windows worker did not receive its isolated-job handshake")
    role, source, receipt, merge = argv
    if role not in ("core", "native"):
        raise ValueError(f"unknown Windows contract lane: {role}")
    SNAP["ensure_clean"](Path(source), merge)
    installed(Path(source), "windows-x86_64", Path(receipt), merge, windows_lane=role)
    return 0


def windows_comparison(tested, lane, target, route, merge, receipt, cold):
    workers = runpy.run_path(str(ROOT / "tests/ci_snapshot_windows_workers.py"))
    runner = timed(target, route, "snapshot", "runner-build", lambda: windows_runner(tested, exact_source=True))
    independent = timed(target, route, "control", "runner-oracle", lambda: windows_runner(tested, exact_source=True))
    if runner != independent:
        raise ValueError("Windows JIT launcher differs between independent exact-source builds")
    current = load_pair(receipt)
    if current != load_pair(cold):
        raise ValueError("Windows compiler/assembler do not match the independent cold pair")
    folder = lane / "verified-three-tools"
    folder.mkdir()
    receipt = audit_receipt(folder, target, merge, dict(current, runner=runner), windows_contract=True)
    del current, runner, independent
    order = (False, True) if route == "direct" else (True, False)
    for parallel in order:
        arm = "windows-concurrent" if parallel else "windows-serial"
        # A nested receipt/arm path can push the unchanged zscan long-name
        # fixture past Win32 MAX_PATH. The full control uses system temp too.
        with workers["scratch_arm"]() as scratch:
            spans, seconds = workers["run_lanes"](Path(__file__).resolve(), tested, scratch,
                                                  receipt, merge, parallel)
        for role, (_, elapsed) in spans.items():
            print(f"SNAPSHOT AB target={target} route={route} arm={arm} phase={role} seconds={elapsed:.3f}", flush=True)
        print(f"SNAPSHOT AB target={target} route={route} arm={arm} phase=downstream-total seconds={seconds:.3f}", flush=True)
    # Full original source install, native tests and genuine recovery. This is
    # intentionally not the same reduced timing window as either active arm.
    timed(target, route, "windows-full-control", "install-contract-and-recovery",
          lambda: installed(copy_source(tested, lane / "windows-full-control"), target))


def main(argv):
    if argv[:1] == ["--windows-lane"]:
        return windows_worker(argv[1:])
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--base-checkout", required=True, type=Path)
    p.add_argument("--base", required=True)
    p.add_argument("--target", required=True, choices=sorted(TARGETS))
    p.add_argument("--routes", choices=("direct", "rebuild", "both"), default="both")
    p.add_argument("--compare-windows-contracts", action="store_true",
                   help="native Windows paired active contract plus separately reported full recovery")
    args = p.parse_args(argv)
    target = args.target
    if args.compare_windows_contracts and target != "windows-x86_64":
        p.error("Windows contract comparison requires --target=windows-x86_64")
    if target != BOOT["host_target"]():
        raise ValueError("the supervised pilot must execute on the requested native host")
    source = args.base_checkout.resolve()
    SNAP["ensure_clean"](source, args.base)
    with tempfile.TemporaryDirectory(prefix="zincar-snapshot-ab-") as tmp:
        scratch = Path(tmp).resolve()
        snapshot = scratch / "same-run-main-snapshot"
        timed(target, "shared", "producer", "exact-base-cold", lambda: SNAP["produce"](
            source, target, args.base, snapshot))
        # Pin the outputs of the local exact-main build in this one supervised job.
        # No pin, tool or approval is accepted from a PR artifact or caller environment.
        pin = SNAP["digest"]((snapshot / "manifest.json").read_bytes())
        seed = SNAP["trusted_bytes"](snapshot, target, args.base,
                                     SNAP["closure"](SNAP["tree"](source, args.base)), pin)
        for route in ("direct", "rebuild") if args.routes == "both" else (args.routes,):
            lane = scratch / route
            lane.mkdir()
            tested = lane / "fixture"
            merge = make_merge(source, tested, args.base, route)
            receipts = lane / "receipts"
            receipts.mkdir()
            receipt = timed(target, route, "snapshot", "prepare", lambda: audit_receipt(
                receipts, target, merge, current_candidate(tested, target, route, seed, route == "rebuild")))
            cold = lane / "independent-cold-receipt"
            cold.mkdir()
            timed(target, route, "cold", "prepare", lambda: ANCHOR["cold"](tested, target, result=cold))
            if load_pair(cold) != load_pair(receipt):
                raise ValueError(f"{route} receipt differs from the independent cold compiler or assembler")
            print(f"SNAPSHOT AB BYTE EXACT target={target} route={route} merge={merge}", flush=True)
            goldens = {}
            if route == "rebuild" and target != "windows-x86_64":
                goldens = timed(target, route, "shared", "synthetic-strict-oracles", lambda: synthetic_oracles(
                    tested, lane, target, merge, cold))
            SNAP["ensure_clean"](tested, merge)
            if args.compare_windows_contracts:
                windows_comparison(tested, lane, target, route, merge, receipt, cold)
                continue
            # Reversed ordering on the second workload to reveal gross warm-up bias.
            for arm in ("cold", "snapshot") if route == "direct" else ("snapshot", "cold"):
                started = perf_counter()
                use = receipt if arm == "snapshot" else None
                timed(target, route, arm, "install-and-contract", lambda: installed(
                    copy_source(tested, lane / (arm + "-installed")), target, use, merge))
                if target != "windows-x86_64":
                    timed(target, route, arm, "strict-semantic", lambda: strict(
                        strict_input(tested, lane / (arm + "-strict"), goldens), target, use, merge))
                print(f"SNAPSHOT AB target={target} route={route} arm={arm} "
                      f"phase=downstream-total seconds={perf_counter() - started:.3f}", flush=True)
    print("SNAPSHOT AB PASS: verified same-run receipts; disposable artifacts deleted; no publication", flush=True)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        sys.exit(f"snapshot A/B: {exc}")
