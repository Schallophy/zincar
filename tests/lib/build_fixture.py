"""Run the CLI build suite in a private source tree."""

from pathlib import Path
import shutil
import subprocess
import sys
import tempfile


SOURCE_DIRS = (
    "asm0", "bin", "bootstrap", "cc", "compiler", "examples",
    "ir", "lib", "limits", "rt", "seed", "tests", "tools",
)


def main():
    executable, tools, scratch, *suite_args = sys.argv[1:]
    root = Path.cwd()
    with tempfile.TemporaryDirectory(prefix="build-tree-", dir=scratch) as directory:
        fixture = Path(directory)
        ignore = shutil.ignore_patterns("__pycache__")
        historical = (root / "bootstrap.lock").exists()
        for name in SOURCE_DIRS:
            if not historical and name in ("seed", "cc", "asm0"):
                continue
            if not historical and name == "bootstrap":
                shutil.copytree(root / "bootstrap/native", fixture / "bootstrap/native")
            else:
                shutil.copytree(root / name, fixture / name, ignore=ignore)
        if historical:
            shutil.copy2(root / "bootstrap.lock", fixture / "bootstrap.lock")
        else:
            # The independent IR printer uses this frozen capacity oracle,
            # not the retired seed compiler or production snapshots.
            (fixture / "seed").mkdir()
            shutil.copy2(root / "seed/limits.zcr", fixture / "seed/limits.zcr")
        return subprocess.run(
            [executable, tools, scratch, *suite_args], cwd=fixture
        ).returncode


if __name__ == "__main__":
    sys.exit(main())
