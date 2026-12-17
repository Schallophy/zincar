"""Native Intel install using a verified cold predecessor, not prebuilt current tools."""
from pathlib import Path
import runpy
import shutil
from time import perf_counter

ROOT = Path(__file__).resolve().parents[1]
PREP = runpy.run_path(str(ROOT / "tests/ci_intel_reuse.py"))
HOST, TEST = (PREP[name] for name in ("HOST", "TEST"))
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
