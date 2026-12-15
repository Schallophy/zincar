"""The canonical text form of an AST.

Why give the tree a text form at all: the tree lives in memory, and the two implementations (Python and
zincar) cannot compare it directly. Comparing the "final generated IR" would also work, but by then the error
is thousands of lines from its source — the IR does not match and you cannot tell whether the parsing broke or the translation was wrong.

## Format

Parentheses denote the hierarchy, one node per line, followed by `@<line>`. **No indentation**:

    (program
    (fn main [x] @3
    (block @3
    (var x @4
    (int 1 @4))
    (while @5
    (bin < @5
    (var-ref x @5)
    (int 10 @5))
    (block @5
    (assign x @6
    (bin + @6
    (var-ref x @6)
    (int 1 @6))))))))

The node names:

| Position | Node |
|---|---|
| Top level | `program` |
| Definition | `fn <name> [<param>, ...]` |
| Statement | `block` `let <name>` `var <name>` `assign <name>` `if` `while` `return` `break` `continue` `expr` |
| Expression | `int <value>` `str <byte count> <hex>` `var-ref <name>` `bin <operator>` `un <operator>` `call <name>` |

## Why parentheses and not indentation

The first version used "two spaces of indentation per level". It works, but it encodes structural information
into whitespace, which has three consequences:

1. **The structure cannot be verified mechanically.** Leave out one child node and the text is still legal,
   the tree has just quietly shrunk. Balanced parentheses are a cheap assertion instead — if the counts of `(` and `)` differ, it is broken.
   This matters especially on the zincar side: the output there is streamed, there is no "whole tree" to look back at.
2. **The diff is all noise.** Move a node one level deeper and the indentation of all its descendants changes,
   dozens of lines turn red, and only one thing changed semantically. The parenthesised form hits only the changed node.
3. **You have to count spaces.** A depth of 8 is 16 spaces, and both humans and models can only go by "it
   looks about right". Parentheses are paired tokens — one glance and they close.

The parameter list uses **square brackets**, not round ones: round parentheses carry exactly one meaning —
a node. The `(n)` in `(fn f (n) ...)` looks like a node, the one in `(fn f [n] ...)` does not; so the "count
the round parentheses to check the structure" assertion needs no exception.

## Why the indentation was removed too (the change in this version)

After the switch to parentheses the indentation was kept as **decoration**, and the documentation said "a
program may ignore it completely". This round removes it, because decoration is not free — it made the dump size O(node count × depth):

- Measured on the Python side: a prefix chain of 10000 levels (10005 nodes) → a dump of **100,190,085 bytes**.
  On average 10 KB of spaces hang in front of every node.
- The zincar side is more expensive: `ind(d)` calls `write` once per level, so 2000 levels means 4 million
  syscalls, most of the 0.66 seconds is system time.
- The depth bound `AST_MAX` = 65536 extrapolates along O(d²) to **4 GB** — the guardrail is still far away, the
  output blows itself up first.

After the removal each node pays only `(` + name + ` @<line>` + `)` + `\n`, and the size is back to O(node count):
the same 10000-level input drops from 100 MB to a few dozen KB.

**The depth is not lost.** The closing parenthesis follows the last child immediately (not on a new line), so
the length of the `))))` run at the end of the file is the depth of the tree — one missing parenthesis is
visible at a glance; balanced parentheses remain that cheap assertion.

And removing the decoration earns one more thing: when a node moves one level deeper its descendants **do not
change by a single byte**, and the diff only hits the node that actually changed. The indentation era could not do this.

## Two deliberate choices

- A variable **reference** is written `var-ref`, not sharing a name with the `var` binding. Otherwise a line `var x @4`
  cannot be told apart in the text as "referring to x" or "declaring x", and if the two implementations mixed them up nobody would notice.
- Strings use "length + hex", for the same reason the token dump does: no negotiating escape rules.

The children of an `if` are, in order: the condition, the then block, and (if present) the else. The third child
of an else if is directly another `if`, not wrapped in a `block` — the structural difference is visible in the parentheses.
"""

from __future__ import annotations

from cc.front import nodes as N


def _node(head: str, nl: bool, kids: list[list[str]]) -> list[str]:
    """The fragment sequence of one node.

    The newline is written **before the children**, not after the node — the closing parenthesis then stays
    on the same line as the last child and the depth of `)))))` is visible at a glance; the root has none.

    `nl` only answers "is this the root": the depth is no longer printed, so it does not have to be passed on.
    """
    out = ["\n"] if nl else []
    out.append("(")
    out.append(head)
    for k in kids:
        out.extend(k)
    out.append(")")
    return out


def _stmt_out(s, nl: bool) -> list[str]:
    if isinstance(s, N.Block):
        return _node(f"block @{s.line}", nl, [_stmt_out(x, True) for x in s.stmts])
    if isinstance(s, N.Let):
        kw = "var" if s.mutable else "let"
        return _node(f"{kw} {s.name} @{s.line}", nl, [_expr_out(s.value, True)])
    if isinstance(s, N.Assign):
        return _node(f"assign {s.name} @{s.line}", nl, [_expr_out(s.value, True)])
    if isinstance(s, N.If):
        kids = [_expr_out(s.cond, True), _stmt_out(s.then, True)]
        if s.otherwise is not None:
            kids.append(_stmt_out(s.otherwise, True))
        return _node(f"if @{s.line}", nl, kids)
    if isinstance(s, N.While):
        return _node(f"while @{s.line}", nl,
                     [_expr_out(s.cond, True), _stmt_out(s.body, True)])
    if isinstance(s, N.Return):
        kids = [] if s.value is None else [_expr_out(s.value, True)]
        return _node(f"return @{s.line}", nl, kids)
    if isinstance(s, N.Break):
        return _node(f"break @{s.line}", nl, [])
    if isinstance(s, N.Continue):
        return _node(f"continue @{s.line}", nl, [])
    if isinstance(s, N.ExprStmt):
        return _node(f"expr @{s.line}", nl, [_expr_out(s.expr, True)])
    # Forgetting the dump for a new node is better than silently dropping it
    raise AssertionError(f"astdump unrecognized statement node: {type(s).__name__}")


def _expr_out(e, nl: bool) -> list[str]:
    if isinstance(e, N.IntLit):
        return _node(f"int {e.value} @{e.line}", nl, [])
    if isinstance(e, N.Str):
        return _node(f"str {len(e.blob)} {e.blob.hex()} @{e.line}", nl, [])
    if isinstance(e, N.Var):
        return _node(f"var-ref {e.name} @{e.line}", nl, [])
    if isinstance(e, N.Bin):
        return _node(f"bin {e.op} @{e.line}", nl,
                     [_expr_out(e.a, True), _expr_out(e.b, True)])
    if isinstance(e, N.Un):
        return _node(f"un {e.op} @{e.line}", nl, [_expr_out(e.operand, True)])
    if isinstance(e, N.Call):
        return _node(f"call {e.callee} @{e.line}", nl,
                     [_expr_out(a, True) for a in e.args])
    raise AssertionError(f"astdump encountered an unrecognized expression node: {type(e).__name__}")


def dump(prog: N.Program) -> str:
    items: list[list[str]] = []
    for it in prog.items:
        if isinstance(it, N.Const):
            # Written apart from `let`: `const N` is a compile-time constant, `let N` a runtime binding.
            # Mixing the same text for both would hide a mistake in either implementation.
            items.append(_node(f"const {it.name} @{it.line}", True,
                               [_expr_out(it.value, True)]))
        else:
            items.append(_node(f"fn {it.name} [{', '.join(it.params)}] @{it.line}", True,
                               [_stmt_out(it.body, True)]))
    return "".join(_node("program", False, items)) + "\n"
