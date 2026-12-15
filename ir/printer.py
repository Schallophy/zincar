"""IR text round-trip checker — the format is the contract.

`parse → to_text` must restore the original byte for byte. If it cannot, the text
format is ambiguous, and "an ambiguous format" makes diffs, snapshot tests and hand-written cases all untrustworthy.

This is also the only reason printer exists: it is the gatekeeper of `--emit=ir`.
"""

from __future__ import annotations

import difflib
import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from limits.limits import apply_recursion_limit
from ir.model import parse, stats, to_text


def main(argv: list[str]) -> int:
    apply_recursion_limit()   # reachable depth is decided by AST_MAX; the default 1000 frames are not enough
    if len(argv) < 2:
        print("Usage: printer.py <file.ir> [--print]", file=sys.stderr)
        return 2

    show = "--print" in argv
    args = [a for a in argv[1:] if not a.startswith("--")]
    path = Path(args[0])

    try:
        src = path.read_text(encoding="utf-8")
    except OSError as e:
        print(f"cannot read {path}: {e}", file=sys.stderr)
        return 2

    try:
        mod = parse(src)
    except Exception as e:
        # The prefix matches cc/main.py and compiler/irprint.zcr: `<file>: error: <message>`.
        # Without the "error: " prefix the same diagnostic from the two implementations cannot be compared with cmp.
        print(f"{path}: error: {e}", file=sys.stderr)
        return 1

    out = to_text(mod)

    if show:
        sys.stdout.write(out)

    if out == src:
        print(f"{path}: round-trip OK  ({stats(mod)})")
        return 0

    print(f"{path}: round-trip mismatch -- the text format is ambiguous or irregularly written",
          file=sys.stderr)
    diff = difflib.unified_diff(src.splitlines(True), out.splitlines(True),
                                "original text", "reprint", n=1)
    sys.stderr.writelines(list(diff)[:40])
    return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv))
