"""Native Intel install using a verified cold predecessor, not prebuilt current tools."""
from pathlib import Path
import argparse
import os
import runpy
import shutil
from statistics import median
import subprocess
import tempfile
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
PREP = runpy.run_path(str(ROOT / "tests/ci_intel_reuse.py"))
HOST, TEST, PY = (PREP[name] for name in ("HOST", "TEST", "PY"))
BOOT = PREP["BOOT"]


def actual_fingerprint(root):
    stage = root / ".build"
    launcher = runpy.run_path(str(root / "tools/jit_tools.py"))
    paths, error = launcher["validate_installed"](root, stage, HOST)
    if error or not paths:
        raise ValueError(error or "missing real Intel install JIT manifest")
    return {role: PREP["digest"](PREP["read_regular"](Path(path), PREP["MAX_BYTES"],
                                                      executable=True))
            for role, path in paths.items()}


def rebuild_current(root, host, expected):
    """Compile the current sources in this checkout and compare all three tools."""
    stage = root / ".build"
    tools = runpy.run_path(str(root / "bin/zincar"))["Tools"](host, "auto")

    def inode(name):
        return (stage / name).stat().st_ino

    before = {name: inode(name) for name in TEST}
    predecessor, assembler = tools.ensure_anchor()
    # Use the same normal unoptimized current compiler/assembler build recipe
    # as cold's driver. Only predecessor bytes are reused for this compile.
    if tools.build_test_tools(predecessor, assembler, tools.anchor_label()) != 0:
        raise ValueError("live rebuilding of the exact Intel checkout failed")
    for name in TEST:
        if (inode(name) == before[name]
                or PREP["digest"](PREP["read_regular"](stage / name, PREP["MAX_BYTES"],
                                                      executable=True)) != expected[name]):
            raise ValueError(f"fresh live compiled tool differs from verified cold bytes: {name}")


def publish_live(root, receipt, manifest_pin):
    identity = PREP["metadata"](root)
    started = perf_counter()
    files = PREP["receive"](receipt, root, identity, manifest_pin)
    PREP["verify_prepared"](root, files, identity)
    received = perf_counter()
    rebuild_current(root, HOST, files)
    rebuilt = perf_counter()
    stage = root / ".build"
    BOOT["publish_posix_install"](root, HOST, stage / "test/zincar1", stage / "test/zincar-as")
    shutil.rmtree(stage / "test")
    got = actual_fingerprint(root)
    if got["jitc"] != files["test/zincar1"] or got["assembler"] != files["test/zincar-as"]:
        raise ValueError("live-rebuilt compiler or assembler not used by the real publisher")
    print(f"INTEL LIVE INSTALL verification={received-started:.3f}s "
          f"fresh-current-equality={rebuilt-received:.3f}s "
          f"publish-and-check={perf_counter()-rebuilt:.3f}s compiler={got['jitc']} "
          f"assembler={got['assembler']}", flush=True)
    return got


def compare(root, receipt, pin):
    identity = PREP["metadata"](root)
    results = {"source": [], "live": []}
    baseline = None
    for index in range(2):
        with tempfile.TemporaryDirectory(prefix="intel-live-install-pair-", dir=receipt.parent) as tmp:
            scratch = Path(tmp).resolve()
            targets = {}
            for mode in results:
                checkout = scratch / mode
                subprocess.run(["git", "clone", "-q", "--no-hardlinks", "--no-checkout",
                                "--", str(root), str(checkout)], cwd=scratch, check=True)
                subprocess.run(["git", "-c", "advice.detachedHead=false", "checkout", "-q",
                                "--detach", identity["revision"]], cwd=checkout, check=True)
                if PREP["metadata"](checkout) != identity or os.path.lexists(checkout / ".build"):
                    raise ValueError("paired installer clone has different checked inputs")
                targets[mode] = checkout
            order = list(results)[::(-1 if index % 2 else 1)]
            for mode in order:
                checkout = targets[mode]
                started = perf_counter()
                endpoint = (["tools/bootstrap.py", "--install"] if mode == "source"
                            else ["tests/ci_intel_live_install.py", "publish"])
                subprocess.run([*PY, *endpoint], cwd=checkout, check=True, timeout=300)
                got = actual_fingerprint(checkout)
                elapsed = perf_counter() - started
                if baseline is None:
                    baseline = got
                elif got["jitc"] != baseline["jitc"] or got["assembler"] != baseline["assembler"]:
                    raise ValueError("same-run source and live rebuild published different compiler tools")
                results[mode].append(elapsed)
                print(f"INTEL LIVE INSTALL PAIR sample={index+1} order={','.join(order)} "
                      f"mode={mode} seconds={elapsed:.3f}", flush=True)
    source, live = results["source"], results["live"]
    seconds = median(a-b for a, b in zip(source, live))
    print(f"INTEL LIVE INSTALL PAIR PASS source={median(source):.3f}s "
          f"live={median(live):.3f}s paired-savings={seconds:.3f}s", flush=True)
    got = publish_live(root, receipt, pin)
    if got["jitc"] != baseline["jitc"] or got["assembler"] != baseline["assembler"]:
        raise ValueError("actual installed checkout differs from paired native builds")
    runpy.run_path(str(root / "tests/ci_source_install.py"))["posix_installed"](HOST)
    if actual_fingerprint(root) != got:
        raise ValueError("native acceptance changed the verified current installation")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("paired", "publish"))
    args = parser.parse_args()
    if not runpy.run_path(str(ROOT / "tests/macho_intel_gate.py"))["native_intel"]():
        raise SystemExit("native Intel install trial requires real Intel macOS")
    if os.path.lexists(ROOT / ".build"):
        raise ValueError("native live install trial requires a pristine checkout")
    receipt = PREP["ci_receipt"](ROOT, os.environ)
    if receipt is None or not os.path.lexists(receipt):
        raise ValueError("live install trial has no completed cold preparation")
    pin = os.environ["ZINCAR_INTEL_COLD_MANIFEST"]
    (compare if args.mode == "paired" else publish_live)(ROOT, receipt, pin)


if __name__ == "__main__":
    main()
