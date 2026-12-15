"""Read the capacity constants from seed/limits.zcr -- the frozen Python-side peer of that source.

## Why this exists

`limits.zcr` is the **single source** for the capacities. The live zincar
sees its own `compiler/limits.zcr` via `include`; the frozen Python side builds
only `seed/`, so this reads `seed/limits.zcr` and the two stop needing sync
-- that is the 2026-12 freeze policy. The Python reference has no include:
rewriting `33554432` in `cc/back/x86_64.py` would leave two truths, the
thing `capcheck.zcr` prevents -- though it only checks `compiler/*.zcr`, not Python.

This module lets the Python side read **the snapshot it owns**, not the live `compiler/`.

## One job only: evaluation

The `const` grammar in `limits.zcr` is narrow (spec/v0.md §3.13): top-level, integer, compile-time,
only able to reference names defined earlier. So no full parser is needed here, just:

    const NAME = <integer or already-defined name> [+-*/ ...] ;

`+ - * / %` and parentheses are supported, with C precedence. Anything unrecognized is an error, never guessed --
a wrong guess yields a capacity that "looks right", which is worse than having no shared source at all.

## Failure must be loud

Unreadable file, unrecognized syntax, an undefined name -- all raise `LimitsError`. No default value is ever used
to fall back on: a default is a second source of truth, merely buried deeper.
"""

from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LIMITS_CE = ROOT / "seed" / "limits.zcr"

_DECL = re.compile(r"^const\s+([A-Za-z_]\w*)\s*=\s*(.+?);\s*$")
_COMMENT = re.compile(r"//.*$")


class LimitsError(Exception):
    """limits.zcr cannot be parsed. Do not fall back -- a fallback means a second source of truth."""


def _strip(line: str) -> str:
    return _COMMENT.sub("", line).strip()


def _eval(expr: str, table: dict[str, int], where: str) -> int:
    """Evaluate the right-hand side of a const. Only integers, names, and + - * / % and parentheses are recognized."""
    # Replace names with their values first; what follows is pure arithmetic.
    def sub(m: re.Match[str]) -> str:
        name = m.group(0)
        if name not in table:
            raise LimitsError(f"{where}: undefined constant {name} (const can only reference names defined earlier)")
        return str(table[name])

    body = re.sub(r"[A-Za-z_]\w*", sub, expr)
    if not re.fullmatch(r"[\d\s+\-*/%()]+", body):
        raise LimitsError(f"{where}: unrecognized token in constant expression: {expr!r}")
    try:
        # The expression is now only integers and operators; eval will not see a name.
        return int(eval(body, {"__builtins__": {}}, {}))  # noqa: S307
    except (SyntaxError, ZeroDivisionError, NameError) as e:
        raise LimitsError(f"{where}: constant expression evaluation failed: {expr!r} ({e})") from e


def load(path: Path = LIMITS_CE) -> dict[str, int]:
    """Parse limits.zcr and return {name: value}."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        raise LimitsError(f"cannot read {path}: {e}") from e

    table: dict[str, int] = {}
    for n, raw in enumerate(text.splitlines(), 1):
        line = _strip(raw)
        if not line or not line.startswith("const"):
            continue
        m = _DECL.match(line)
        if m is None:
            raise LimitsError(f"{path.name}:{n}: cannot parse const on this line: {raw.strip()!r}")
        name, expr = m.group(1), m.group(2)
        if name in table:
            raise LimitsError(f"{path.name}:{n}: constant {name} is defined twice")
        table[name] = _eval(expr, table, f"{path.name}:{n}")
    if not table:
        raise LimitsError(f"{path.name}: not a single const -- wrong path?")
    return table


_T = load()

#: Entry-stack size. Tree traversal is post-order recursion, so the stack must first carry AST_MAX frames before any guardrail can speak.
STACK_BYTES: int = _T["STACK_BYTES"]
#: AST node limit -- the basis for deriving the stack size; read out so tests can pin that relationship.
AST_MAX: int = _T["AST_MAX"]
#: Source / IR text limit.
SRC_MAX: int = _T["SRC_MAX"]
#: IR text limit. Now separate from SRC_MAX -- measured IR growth peaks at 11.65x, and sharing one number
#: would let the self-hosting compiler emit IR its own IR reader cannot read back.
IR_TEXT_MAX: int = _T["IR_TEXT_MAX"]
#: Maximum number of operands per instruction (derived from IR_TOK_MAX).
IR_ARGS_MAX: int = _T["IR_ARGS_MAX"]
#: Upper bound on the stack frame of each tree-traversal level (measured at about 1.4 KB).
STACK_FRAME: int = _T["STACK_FRAME"]

# ---------------------------------------------------------------------------
# CPython recursion limit
# ---------------------------------------------------------------------------
#
# Expression parsing (parse_bin) and tree traversal (codegen / astdump) are both recursive; the depth bound is
# AST_MAX: at least one node per level. CPython defaults to 1000 frames but is measured to reach only 493 levels -- two
# orders of magnitude worse than zincar's side, so one input passes on one side and raises `RecursionError` on the other.
#
# Since 3.11, Python-to-Python calls no longer consume the C stack, so raising the limit is safe; 65000 levels measured
# levels use only 25 MiB. A margin of 6 frames per level is kept here (parse_bin 2 frames plus a few for traversal/lowering).
# On 3.9/3.10 those calls do consume the C stack, so cc/main.py runs itself on a 64 MiB thread there (its __main__).
# Directly running ir/printer.py or ir/interp.py on 3.9/3.10 skips that shim and keeps the main-thread stack;
# the supported entry points (bin/zincar / zincarc / tools/bootstrap.py) go through cc/main.py.
#
# Why not a language-level depth limit: that would write CPython's recursion details into the spec. The zincar side
# already covers that same depth with a 96 MiB stack; the two sides should align on the **implementation**, not on the law.
RECURSION_LIMIT: int = AST_MAX * 6


def apply_recursion_limit() -> None:
    """Raise the CPython recursion limit to cover the reachable depth. Call once at each CLI entry point."""
    import sys

    if sys.getrecursionlimit() < RECURSION_LIMIT:
        sys.setrecursionlimit(RECURSION_LIMIT)



if __name__ == "__main__":
    import sys

    for k, v in _T.items():
        print(f"{k:16s} {v}")
    sys.exit(0)
