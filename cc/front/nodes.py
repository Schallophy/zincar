"""AST nodes.

The difference from IR: an AST looks like source code (it has `if`, `while`, variable names),
an IR looks like instructions (only labels and jumps). The frontend's job is to lower the former into the latter.

No type field is introduced here on purpose. v0 has exactly one type, i64; writing a type nobody checks
would be worse than admitting it — when S5 brings in a real type system these nodes will be revisited,
rather than being blocked by a field that "pretends to have types".
"""

from __future__ import annotations

import typing
from dataclasses import dataclass, field


# ---------------------------------------------------------------- expressions

@dataclass
class IntLit:
    value: int
    line: int


@dataclass
class Var:
    name: str
    line: int


@dataclass
class Str:
    """String literal. Its value is an address, not a "string object"."""
    blob: bytes
    line: int


@dataclass
class Bin:
    op: str
    a: "Expr"
    b: "Expr"
    line: int


@dataclass
class Un:
    op: str          # "-" | "!"
    operand: "Expr"
    line: int


@dataclass
class Call:
    callee: str
    args: list["Expr"]
    line: int


Expr = typing.Union[IntLit, Str, Var, Bin, Un, Call]


# ---------------------------------------------------------------- statements

@dataclass
class Block:
    stmts: list["Stmt"]
    line: int = 0


@dataclass
class Let:
    name: str
    value: Expr
    mutable: bool
    line: int


@dataclass
class Assign:
    name: str
    value: Expr
    line: int


@dataclass
class If:
    cond: Expr
    then: Block
    otherwise: "Stmt | None"
    line: int


@dataclass
class While:
    cond: Expr
    body: Block
    line: int


@dataclass
class Return:
    value: Expr | None
    line: int


@dataclass
class Break:
    line: int


@dataclass
class Continue:
    line: int


@dataclass
class ExprStmt:
    expr: Expr
    line: int


Stmt = typing.Union[Block, Let, Assign, If, While, Return, Break, Continue, ExprStmt]


# ---------------------------------------------------------------- top level

@dataclass
class Const:
    """`const N = expr;` — top level only.

    The value disappears once the lowering layer has evaluated it, so it needs no IR
    instruction and no runtime notion of a "constant". It stays in the tree because the
    AST dump must show it: `(const N @1 (int 5))` beats "a variable suddenly became 5".
    """
    name: str
    value: Expr
    line: int


@dataclass
class Fn:
    name: str
    params: list[str]
    body: Block
    line: int


@dataclass
class Program:
    items: list[Fn | Const] = field(default_factory=list)
