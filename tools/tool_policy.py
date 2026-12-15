"""Compiler-tool builds only. Applications keep the public CLI's own defaults."""
from pathlib import Path
import subprocess

ROOT = Path(__file__).resolve().parents[1]
COMPILER_STACK = "--stack=compiler"


def tool_stack_args(compiler, target_flag, *, wrapped):
    """Select the tool profile by the invoking compiler's capability, not its path."""
    # windows_bridge.cas accepts exactly input + target. Even an option probe
    # violates its ABI. Its historical startup already supplies the large stack.
    if wrapped:
        return []

    # Older native tools also have the large startup, but reject the option
    # with usage (2). Retry transient POSIX signals as in the host driver;
    # never interpret a crash, failed compilation or launch error as legacy.
    for _ in range(3):
        result = subprocess.run([compiler, "examples/hello.zcr", target_flag, COMPILER_STACK],
                                cwd=ROOT, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if result.returncode >= 0:
            break
    if result.returncode == 2:
        return []
    result.check_returncode()
    return [COMPILER_STACK]


if __name__ == "__main__":
    # The POSIX kit builder already uses the current public CLI.
    print(COMPILER_STACK)
