"""Compiler-tool builds only. Applications keep the public CLI's own defaults."""
from pathlib import Path
from math import prod
import re
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[1]
COMPILER_STACK = "--stack=compiler"

LIVE_MODULE_LISTS = {
    "main": (ROOT / "compiler/main.modules", "compiler/main.modules"),
    "as": (ROOT / "compiler/as.modules", "compiler/as.modules"),
    "jitc": (ROOT / "compiler/jitc.modules", "compiler/jitc.modules"),
}


def live_module_args(kind, *, absolute=False):
    """The explicit source registry for one live compiler-side entry."""
    manifest, label = LIVE_MODULE_LISTS[kind]
    source = manifest.read_bytes().decode("ascii").replace("\r\n", "\n")
    names = source.split("\n")[:-1]
    # Mirror the live compiler's INC_MAX and PATH_MAX, not a recipe-specific ceiling.
    if (not source.endswith("\n") or not 1 <= len(names) <= 512
            or len(names) != len(set(names))
            or any(len(name) >= 1024 or not re.fullmatch(r"compiler/[a-z0-9_]+\.zcr", name)
                   or not (ROOT / name).is_file() for name in names)):
        raise ValueError("invalid live compiler module list: " + label)
    return ["--module-source=" + (str(ROOT / name) if absolute else name)
            for name in names]


def live_main_module_args(*, absolute=False):
    return live_module_args("main", absolute=absolute)


def live_as_module_args(*, absolute=False):
    return live_module_args("as", absolute=absolute)


def live_jitc_module_args(*, absolute=False):
    return live_module_args("jitc", absolute=absolute)


def snapshot_module_args(root, kind):
    """Read one frozen snapshot's local module manifest, relative to its src root."""
    root = Path(root).resolve()
    if kind not in ("main", "as", "jitc"):
        raise ValueError("unknown compiler module entry: " + str(kind))
    manifest = root / "compiler" / (kind + ".modules")
    if not manifest.exists():
        return []
    label = "compiler/" + kind + ".modules"
    if manifest.resolve() != manifest or not manifest.is_file():
        raise ValueError("expected regular compiler module manifest: " + label)
    source = manifest.read_bytes().decode("ascii").replace("\r\n", "\n")
    names = source.split("\n")[:-1]
    # Mirror the live compiler's INC_MAX and PATH_MAX, and keep every listed
    # source inside the snapshot itself.
    if (not source.endswith("\n") or not 1 <= len(names) <= 512
            or len(names) != len(set(names))
            or any(len(name) >= 1024 or not re.fullmatch(r"compiler/[a-z0-9_]+\.zcr", name)
                   or (root / name).resolve() != root / name
                   or not (root / name).is_file() for name in names)):
        raise ValueError("invalid snapshot compiler module list: " + label)
    return ["--module-source=" + name for name in names]


def live_stack_mib():
    """Read the live pinned-AST and recursive-frame policy; no eval."""
    limits = (ROOT / "compiler/limits.zcr").read_text(encoding="utf-8")

    def product(name):
        pattern = r"(?m)^const " + re.escape(name) + r"\s*=\s*(\d+(?:\s*\*\s*\d+)*)\s*;"
        match = re.search(pattern, limits)
        if not match:
            raise ValueError("missing or nonliteral compiler policy: " + name)
        return prod(int(part) for part in match[1].split("*"))

    ast, record, frame = map(product, ("AST_BYTES", "AST_NODE_BYTES", "STACK_FRAME"))
    if ast % record:
        raise ValueError("AST byte budget must encode whole records")
    mib, partial = divmod(ast // record * frame, 1024 * 1024)
    if partial or not 1 <= mib <= 1024:
        raise ValueError("live compiler stack policy must be 1..1024 whole MiB")
    return mib


LIVE_COMPILER_STACK = f"--stack={live_stack_mib()}MiB"


def tool_stack_args(compiler, target_flag, *, wrapped, live=False):
    """Select the tool profile by the invoking compiler's capability, not its path."""
    # windows_bridge.cas accepts exactly input + target. Even an option probe
    # violates its ABI. Its historical startup already supplies the large stack.
    if wrapped:
        if live:
            raise ValueError("live tools require a native predecessor with explicit stack policy")
        return []

    # Older native tools also have the large startup, but reject the option
    # with usage (2). Retry transient POSIX signals as in the host driver;
    # never interpret a crash, failed compilation or launch error as legacy.
    for _ in range(3):
        result = subprocess.run([compiler, "examples/hello.zcr", target_flag, COMPILER_STACK],
                                cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode >= 0:
            break
    if result.returncode == 2 and not live:
        return []
    result.check_returncode()
    return [LIVE_COMPILER_STACK if live else COMPILER_STACK]


if __name__ == "__main__":
    legacy = {
        "--live-main-module-args": "main",
        "--live-as-module-args": "as",
        "--live-jitc-module-args": "jitc",
    }
    if len(sys.argv) == 2 and sys.argv[1] in legacy:
        print("\n".join(live_module_args(legacy[sys.argv[1]])))
    elif len(sys.argv) == 1:
        # The POSIX kit builder already uses the current public CLI.
        print(LIVE_COMPILER_STACK)
    else:
        sys.exit("usage: tool_policy.py [--live-main-module-args | --live-as-module-args | --live-jitc-module-args]")
