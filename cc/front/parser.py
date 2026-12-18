"""Parsing: token sequence → AST.

Recursive descent plus precedence climbing. Statements are one function per level; expressions have only
`parse_bin(minp)`, with operator precedence in the `_BIN_PREC` table — isomorphic to `compiler/parser.zcr`.

Grammar (v0.1, the full version is in spec/v0.md):

    program  := (fn | const)*
    fn       := "fn" IDENT "(" [IDENT ("," IDENT)*] ")" block
    block    := "{" stmt* "}"
    stmt     := "let" IDENT "=" expr ";"
              | "var" IDENT "=" expr ";"
              | IDENT ":=" expr ";"
              | IDENT "=" expr ";"
              | "if" "(" expr ")" block ["else" (block | stmt)]
              | "while" "(" expr ")" block
              | "return" [expr] ";"
              | "break" ";" | "continue" ";"
              | block | expr ";"
    expr     := binary operators climb left-associatively per _BIN_PREC; prefix "-"|"!"|"~" may stack
    primary  := INT | STR | IDENT ["(" [expr ("," expr)*] ")"] | "(" expr ")"
"""

from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from cc.front import nodes as N
from limits.limits import apply_recursion_limit
from cc.front.lexer import LexError, Token, tokenize

# `astdump` is deliberately **not** imported here: it only serves the command-line dump exit of
# `parser.py` (the `dump(prog)` line inside `main()`); the build chain goes through `parse_source`
# and never touches it. At module top level every cold build of seed/ would have to load 164 lines of
# unused code, and it would make "the dump format" look like part of the parser — it is not, it is the
# referee (the format is defined in `cc/front/astdump.py`, and `compiler/astdump.zcr` follows it).
# Instead it is imported lazily inside `main()`: the debug exit still works, the build chain is narrower.


class ParseError(Exception):
    def __init__(self, msg: str, line: int, col: int):
        super().__init__(msg)
        self.msg, self.line, self.col = msg, line, col



class Parser:
    def __init__(self, toks: list[Token]):
        self.toks = toks
        self.i = 0

    # ------------------------------------------------------------ basics
    def peek(self, k: int = 0) -> Token:
        j = self.i + k
        return self.toks[j] if j < len(self.toks) else self.toks[-1]

    def next(self) -> Token:
        t = self.toks[self.i]
        if t.kind != "eof":
            self.i += 1
        return t

    def at_op(self, *texts: str) -> bool:
        return self.peek().is_op(*texts)

    def at_kw(self, *texts: str) -> bool:
        return self.peek().is_kw(*texts)

    def eat_op(self, *texts: str) -> Token | None:
        return self.next() if self.at_op(*texts) else None

    def expect_op(self, text: str, ctx: str = "") -> Token:
        if not self.at_op(text):
            raise self.err(f"expected {text!r}{ctx}, but got '{self.peek()}'")
        return self.next()

    def expect_ident(self, ctx: str = "") -> Token:
        tok = self.peek()
        if tok.kind != "ident":
            raise self.err(f"Expected identifier {ctx}, but read '{tok}'")
        return self.next()

    def err(self, msg: str) -> ParseError:
        tok = self.peek()
        return ParseError(msg, tok.line, tok.col)

    # ------------------------------------------------------------ top level
    def parse_program(self) -> N.Program:
        prog = N.Program()
        while self.peek().kind != "eof":
            if self.at_kw("const"):
                prog.items.append(self.parse_const())
            elif self.at_kw("fn"):
                prog.items.append(self.parse_fn())
            else:
                raise self.err(f"Only fn and const are allowed at the top level; actually read {self.peek()}")
        if not prog.items:
            raise self.err("The file contains no functions")
        return prog

    def parse_const(self) -> N.Const:
        kw = self.next()                       # "const"
        name = self.expect_ident("(constant name)").text
        self.expect_op("=", "(constant value)")
        value = self.parse_expr()
        self.expect_op(";", "(end of constant declaration)")
        return N.Const(name, value, kw.line)

    def parse_fn(self) -> N.Fn:
        kw = self.next()                       # "fn"
        name = self.expect_ident("(function name)").text
        self.expect_op("(", "(parameter table)")

        params: list[str] = []
        if not self.at_op(")"):
            while True:
                tok = self.expect_ident("(parameter name)")
                if tok.text in params:
                    raise ParseError(f"duplicate parameter {tok.text}", tok.line, tok.col)
                if self.at_op(":"):
                    raise self.err("Type annotations are not yet implemented: v0 only supports i64, so write the parameter name directly")
                params.append(tok.text)
                if not self.eat_op(","):
                    break
        self.expect_op(")", "(parameter table)")

        if self.at_op("{"):
            body = self.parse_block()
        else:
            raise self.err(f"function {name} is missing a function body {{ ... }}")

        return N.Fn(name, params, body, kw.line)

    def parse_block(self) -> N.Block:
        lb = self.expect_op("{")
        stmts: list[N.Stmt] = []
        while not self.at_op("}"):
            if self.peek().kind == "eof":
                raise self.err("Code block is not closed (missing })")
            stmts.append(self.parse_stmt())
        self.expect_op("}")
        return N.Block(stmts, lb.line)

    # ------------------------------------------------------------ statements
    def parse_stmt(self) -> N.Stmt:
        tok = self.peek()

        if tok.is_kw("let", "var"):
            return self.parse_binding()
        if tok.is_kw("if"):
            return self.parse_if()
        if tok.is_kw("while"):
            return self.parse_while()
        if tok.is_kw("return"):
            self.next()
            value = None if self.at_op(";") else self.parse_expr()
            self.expect_op(";", "(end of return statement)")
            return N.Return(value, tok.line)
        if tok.is_kw("break", "continue"):
            self.next()
            self.expect_op(";", "(end of break statement)" if tok.text == "break" else "(end of continue statement)")
            return (N.Break if tok.text == "break" else N.Continue)(tok.line)
        if tok.is_op("{"):
            return self.parse_block()

        if tok.kind == "ident" and self.peek(1).is_op(":") and self.peek(2).is_op("="):
            name = self.next()
            colon, eq = self.next(), self.next()
            if colon.line != eq.line or colon.col + 1 != eq.col:
                raise ParseError("write := without whitespace between : and =", colon.line, colon.col)
            value = self.parse_expr()
            self.expect_op(";", "(end of bind statement)")
            return N.Let(name.text, value, mutable=True, line=name.line)

        # Assignment versus expression statement: IDENT "=" but "==" is a separate token, no misdetection
        if tok.kind == "ident" and self.peek(1).is_op("="):
            name = self.next().text
            self.next()                       # "="
            value = self.parse_expr()
            self.expect_op(";", "(end of assignment statement)")
            return N.Assign(name, value, tok.line)

        expr = self.parse_expr()
        self.expect_op(";", "(end of expression statement)")
        return N.ExprStmt(expr, tok.line)

    def parse_binding(self) -> N.Let:
        kw = self.next()                      # let / var
        name = self.expect_ident("(variable name)").text
        if self.at_op(":"):
            raise self.err("Type annotations are not yet implemented: v0 only supports i64; write `let x = ...` directly")
        self.expect_op("=", "(binding must be initialized)")
        value = self.parse_expr()
        self.expect_op(";", "(end of bind statement)")
        return N.Let(name, value, mutable=(kw.text == "var"), line=kw.line)

    def parse_if(self) -> N.If:
        kw = self.next()                      # "if"
        self.expect_op("(", "(if condition)")
        cond = self.parse_expr()
        self.expect_op(")", "(if condition)")
        then = self.parse_block()

        otherwise = None
        if self.at_kw("else"):
            self.next()
            otherwise = self.parse_if() if self.at_kw("if") else self.parse_block()
        return N.If(cond, then, otherwise, kw.line)

    def parse_while(self) -> N.While:
        kw = self.next()                      # "while"
        self.expect_op("(", "(while condition)")
        cond = self.parse_expr()
        self.expect_op(")", "(while condition)")
        return N.While(cond, self.parse_block(), kw.line)

    # ------------------------------------------------------------ expressions
    # Precedence climbing, isomorphic to parse_bin in compiler/parser.zcr.
    #
    # It used to be one function per level (parse_or → parse_and → … → parse_mul); each extra level of
    # parentheses re-walked the whole chain, so an expression of depth d pressed 11d Python stack
    # frames — measured, a depth of ~66 already raised RecursionError. Now each level costs 2 frames.
    #
    # The precedence table is the single source of truth; both implementations must agree (tests/parse.sh):
    #
    #     1  ||            2  &&            3  |             4  ^
    #     5  &             6  == !=         7  < <= > >=
    #     8  << >>         9  + -          10  * / %
    #
    # 0 means "the current position is not a binary operator".
    _BIN_PREC = {
        "||": 1, "&&": 2, "|": 3, "^": 4, "&": 5,
        "==": 6, "!=": 6,
        "<": 7, "<=": 7, ">": 7, ">=": 7,
        "<<": 8, ">>": 8,
        "+": 9, "-": 9,
        "*": 10, "/": 10, "%": 10,
    }

    def bin_prec(self) -> int:
        tok = self.peek()
        if tok.kind != "op":
            return 0
        return self._BIN_PREC.get(tok.text, 0)

    def parse_expr(self) -> N.Expr:
        return self.parse_bin(1)

    # minp = 1 is the lowest precedence (||). The right operand demands a strictly higher precedence, so
    # operators of the same level are left-associative — exactly equivalent to the old "one while loop per level".
    #
    # Prefix operators (chains like `- - x`) used to be self-recursive, one frame per level; they are folded
    # in here: count the prefix operators, then build the nodes from the outside in — same allocation order.
    def parse_bin(self, minp: int) -> N.Expr:
        ops: list[Token] = []
        while self.at_op("-", "!", "~"):
            ops.append(self.next())

        if ops:
            node = self.parse_primary()
            for tok in reversed(ops):
                node = N.Un(tok.text, node, tok.line)
        else:
            node = self.parse_primary()

        while True:
            pr = self.bin_prec()
            if pr == 0 or pr < minp:
                return node
            tok = self.next()
            node = N.Bin(tok.text, node, self.parse_bin(pr + 1), tok.line)

    def parse_primary(self) -> N.Expr:
        tok = self.peek()

        if tok.kind == "int":
            self.next()
            return N.IntLit(tok.value, tok.line)

        if tok.kind == "str":
            self.next()
            return N.Str(tok.blob, tok.line)

        if tok.kind == "ident":
            self.next()
            if self.at_op("("):
                self.next()
                args: list[N.Expr] = []
                if not self.at_op(")"):
                    while True:
                        args.append(self.parse_bin(1))
                        if not self.eat_op(","):
                            break
                self.expect_op(")", "(parameter table)")
                return N.Call(tok.text, args, tok.line)
            return N.Var(tok.text, tok.line)

        if tok.is_op("("):
            self.next()
            inner = self.parse_bin(1)
            self.expect_op(")", "(parenthesized expression)")
            return inner

        raise self.err(f"expected expression, but got '{tok}'")


def parse_source(src: str) -> N.Program:
    return Parser(tokenize(src)).parse_program()


def main(argv: list[str]) -> int:
    apply_recursion_limit()   # reachable depth is decided by AST_MAX; the default 1000 frames are not enough
    if len(argv) < 2:
        print("Usage: parser.py <file.zcr>", file=sys.stderr)
        return 2
    path = Path(argv[1])
    try:
        src = path.read_bytes().decode("latin-1")
    except OSError as e:
        print(f"cannot read {path}: {e}", file=sys.stderr)
        return 2
    try:
        prog = parse_source(src)
    except LexError as e:
        print(f"{path}:{e.line}:{e.col}: lexical error: {e.msg}", file=sys.stderr)
        return 1
    except ParseError as e:
        print(f"{path}:{e.line}:{e.col}: syntax error: {e.msg}", file=sys.stderr)
        return 1
    from cc.front.astdump import dump   # lazy import: only the dump exit needs it
    sys.stdout.write(dump(prog))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
