"""Lowering: AST → IR.

This is the one place in the whole frontend that needs to be "thought through". Three rules decide its shape:

1. **A local variable is a temporary.** `var x = 0` binds directly to `t0`, so `x = x + 1` later
   emits `t0 = t0 + 1`. The IR is not SSA, so a variable can be assigned over and over: no alloca, no
   memory, no registers to think about — this one rule saves thousands of lines.

2. **A comparison produces 0/1**, not a flag. `a < b` is an ordinary Binop whose result is an ordinary
   value. Whether the backend likes setcc or csel is not the frontend's business.

3. **Control flow only goes down.** The only thing `if` and `while` do is allocate labels and emit jumps.
   Every structured statement of the AST is flattened away here and never exists again.

One counter-intuitive detail: when `let x = e` finds that `e` already computed an "unclaimed" temporary,
it just takes it over instead of emitting a Copy. That makes `let x = a + b` produce a single instruction,
and it lets hand-written IR be byte-identical to the compiler's output — one meaningless copy less, one
snapshot jitter less.
"""

from __future__ import annotations

import sys
from dataclasses import dataclass
from pathlib import Path

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from cc.front import nodes as N
from limits.limits import apply_recursion_limit
from cc.front.parser import ParseError, parse_source
from ir.interp import IRRuntimeError, apply_binop
from ir.model import (
    Alloca, Binop, Branch, Call, Const, Copy, Func, Global, Jump, Label, Load,
    Module, Ret, Store, Syscall, Val, arg, imm, to_text, tmp,
)


# The builtin table: name → (argument count, has a return value).
#
# Why builtins and not a standard library: each of them corresponds to one IR instruction and has no
# function body to write. `alloc` is Alloca, `get8` is Load, `sys_write` is Syscall. Writing a
# `fn alloc(n)` in zincar source is impossible — the language has no "allocate" action.
#
# rt/zcr.zcr wraps `print` / `strlen` / `memcpy` on top of these primitives, and that is the
# interface a programmer should see. The dividing line is clear: **things at the IR instruction level are
# builtins, things that can be written with builtins belong to the library.**
BUILTINS = {
    "alloc":   (1, True),
    "get64":   (1, True),
    "get8":    (1, True),
    "put64":   (2, False),
    "put8":    (2, False),
    "sys_read":  (3, True),
    "sys_write": (3, True),
    "sys_open":  (2, True),
    "sys_close": (1, True),
    "sys_exit":  (1, False),
}


class GenError(Exception):
    def __init__(self, msg: str, line: int):
        super().__init__(msg)
        self.msg, self.line = msg, line


@dataclass
class Binding:
    val: Val
    mutable: bool
    how: str = "let"        # "param" | "let" | "var" — only used for error messages


class FuncGen:
    """Generate a single function.

    The label numbering starts at 1 and L0 is reserved for the function entry; if the body contains no
    jump at all, the entry label is pointless and is not emitted in the end (see run).
    """

    def __init__(self, fn: N.Fn, sigs: dict[str, int], consts: dict[str, int],
                 mod: Module, strtab: dict[bytes, str]):
        self.fn = fn
        self.sigs = sigs
        self.consts = consts
        self.mod = mod
        self.strtab = strtab
        self.body: list = []
        self.ntmp = 0
        self.nlab = 1
        self.owned: set[int] = set()      # the numbers of temporaries already bound to a variable
        self.scopes: list[dict[str, Binding]] = [{}]
        self.loops: list[tuple[str, str]] = []   # (continue target, break target)

        for i, p in enumerate(fn.params):
            self.declare(p, arg(i), mutable=False, line=fn.line, how="param")

    # ------------------------------------------------------------ basics
    def new_tmp(self) -> int:
        n = self.ntmp
        self.ntmp += 1
        return n

    def label(self) -> str:
        name = f"L{self.nlab}"
        self.nlab += 1
        return name

    def emit(self, ins) -> None:
        self.body.append(ins)

    def terminated(self) -> bool:
        """Whether the current basic block already ends with ret / jmp."""
        return bool(self.body) and isinstance(self.body[-1], (Ret, Jump))

    def declare(self, name: str, val: Val, mutable: bool, line: int,
                how: str = "let") -> None:
        scope = self.scopes[-1]
        if name in scope:
            raise GenError(f"Variable {name} is defined more than once in the same scope", line)
        scope[name] = Binding(val, mutable, how)

    def find(self, name: str) -> Binding | None:
        """Look for a binding from the inside out; None if there is none.

        find is separate because "not found" has two meanings: not local but perhaps a constant of the same
        name, and not there at all. Expressing the former with an exception would make the normal path exceptional.
        """
        for scope in reversed(self.scopes):
            if name in scope:
                return scope[name]
        return None

    def lookup(self, name: str, line: int) -> Binding:
        b = self.find(name)
        if b is None:
            raise GenError(f"Undefined variable {name}", line)
        return b

    # ------------------------------------------------------------ statements
    def stmt(self, s: N.Stmt) -> None:
        if isinstance(s, N.Block):
            self.scopes.append({})
            for inner in s.stmts:
                self.stmt(inner)
            self.scopes.pop()
        elif isinstance(s, N.Let):
            self.st_binding(s)
        elif isinstance(s, N.Assign):
            self.st_assign(s)
        elif isinstance(s, N.If):
            self.st_if(s)
        elif isinstance(s, N.While):
            self.st_while(s)
        elif isinstance(s, N.Return):
            self.emit(Ret(None if s.value is None else self.expr(s.value)))
        elif isinstance(s, N.Break):
            if not self.loops:
                raise GenError("break is not in any loop", s.line)
            self.emit(Jump(self.loops[-1][1]))
        elif isinstance(s, N.Continue):
            if not self.loops:
                raise GenError("continue is not in any loop", s.line)
            self.emit(Jump(self.loops[-1][0]))
        elif isinstance(s, N.ExprStmt):
            if isinstance(s.expr, N.Call):
                self.emit_call(s.expr, want_dst=False)
            else:
                self.expr(s.expr)       # the result is dropped: the IR has no side effects, keeping it is harmless
        else:
            raise GenError(f"Unimplemented statement type {type(s).__name__}", getattr(s, "line", 0))

    def st_binding(self, s: N.Let) -> None:
        v = self.expr(s.value)
        if v.kind == "imm":
            t = self.new_tmp()
            self.emit(Const(t, v.n))
            # The fresh temporary is immediately "claimed" by this name. Without the claim, a later
            # `let st = i` would treat i's slot as an unclaimed temporary and take it over, and st and i
            # would become the same slot — changing i would change st. This is not an optimisation
            # question, it is a semantics question.
            self.owned.add(t)
            val = tmp(t)
        elif v.kind == "tmp" and v.n not in self.owned:
            self.owned.add(v.n)          # claim it: saves a meaningless Copy
            val = v
        else:
            t = self.new_tmp()
            self.emit(Copy(t, v))
            self.owned.add(t)
            val = tmp(t)
        self.declare(s.name, val, s.mutable, s.line, "var" if s.mutable else "let")

    def st_assign(self, s: N.Assign) -> None:
        b = self.lookup(s.name, s.line)
        if not b.mutable:
            if b.how == "param":
                raise GenError(
                    f"The argument {s.name} is read-only: first let m = {s.name}; then modify m", s.line)
            raise GenError(
                f"{s.name} is a let binding and cannot be reassigned (use var {s.name} = ... to change it)",
                s.line)

        dst = b.val.n
        e = s.value
        # Target-directed evaluation: `x = a + b` is written directly as `t_x = a + b`, no extra temporary
        if isinstance(e, N.Bin) and e.op not in ("&&", "||"):
            a = self.expr(e.a)
            c = self.expr(e.b)
            self.emit(Binop(dst, e.op, a, c))
        elif isinstance(e, N.IntLit):
            self.emit(Const(dst, e.value))
        else:
            v = self.expr(e)
            if v != b.val:
                self.emit(Copy(dst, v))

    def st_if(self, s: N.If) -> None:
        cond = self.as_temp(self.expr(s.cond))
        l_then = self.label()
        l_else = self.label()
        self.emit(Branch(cond, l_then, l_else))

        self.emit(Label(l_then))
        self.stmt(s.then)

        if s.otherwise is None:
            self.emit(Label(l_else))
            return

        l_end = self.label()
        if not self.terminated():
            self.emit(Jump(l_end))
        self.emit(Label(l_else))
        self.stmt(s.otherwise)
        self.emit(Label(l_end))

    def st_while(self, s: N.While) -> None:
        l_cond = self.label()
        l_body = self.label()
        l_exit = self.label()

        self.emit(Jump(l_cond))
        self.emit(Label(l_cond))
        cond = self.as_temp(self.expr(s.cond))
        self.emit(Branch(cond, l_body, l_exit))

        self.emit(Label(l_body))
        self.loops.append((l_cond, l_exit))
        self.stmt(s.body)
        self.loops.pop()
        self.emit(Jump(l_cond))
        self.emit(Label(l_exit))

    # ------------------------------------------------------------ expressions
    def expr(self, e: N.Expr) -> Val:
        if isinstance(e, N.IntLit):
            return imm(e.value)

        if isinstance(e, N.Str):
            t = self.new_tmp()
            self.emit(Global(t, self.intern(e.blob)))
            return tmp(t)

        if isinstance(e, N.Var):
            b = self.find(e.name)
            if b is not None:
                return b.val
            # Not local → perhaps a constant. Every reference emits a fresh Const and does not reuse the
            # previous temporary: that temporary may already have been claimed by `let x = N`, and
            # reusing it would make two variables share one slot.
            v = self.consts.get(e.name)
            if v is not None:
                t = self.new_tmp()
                self.emit(Const(t, v))
                return tmp(t)
            raise GenError(f"Undefined variable {e.name}", e.line)

        if isinstance(e, N.Bin):
            if e.op == "&&":
                return self.logic(e, is_and=True)
            if e.op == "||":
                return self.logic(e, is_and=False)
            a = self.expr(e.a)
            b = self.expr(e.b)
            t = self.new_tmp()
            self.emit(Binop(t, e.op, a, b))
            return tmp(t)

        if isinstance(e, N.Un):
            v = self.expr(e.operand)
            t = self.new_tmp()
            if e.op == "-":
                self.emit(Binop(t, "-", imm(0), v))
            elif e.op == "!":
                self.emit(Binop(t, "==", v, imm(0)))
            elif e.op == "~":
                self.emit(Binop(t, "^", v, imm(-1)))
            else:
                raise GenError(f"Unary operation {e.op} is not implemented", e.line)
            return tmp(t)

        if isinstance(e, N.Call):
            return self.emit_call(e, want_dst=True)

        raise GenError(f"Unimplemented expression type {type(e).__name__}", getattr(e, "line", 0))

    def as_temp(self, v: Val) -> Val:
        """Drop an immediate into a temporary.

        The argument slots and the condition slot are "value slots", not "operand slots": a Binop can
        compute with an immediate directly, but `br` and `call` demand a definite value at every
        position. `br 0, L1, L2` is invalid in the IR text format — that is not a coincidence, it is
        there so the backend need not judge "constant or value" at every position.
        """
        if v.kind != "imm":
            return v
        t = self.new_tmp()
        self.emit(Const(t, v.n))
        return tmp(t)

    def intern(self, blob: bytes) -> str:
        """Strings with the same content share one symbol.

        Deduplication is not only about space: it makes the output **stable**. Without it, the same source
        compiled twice could swap .str3 and .str4 because of a different traversal order, and the byte
        comparison of S4 would never pass.

        Every literal gets a trailing 0 — that is not a C habit, it is **the only workable convention in a
        language without a length field**: `zcr_strlen` can only end by finding a 0. Without it a string runs
        on to the end of the data segment and the content read depends on whatever data happens to follow.
        """
        sym = self.strtab.get(blob)
        if sym is not None:
            return sym
        sym = f".str{len(self.strtab)}"
        self.strtab[blob] = sym
        self.mod.data[sym] = blob + b"\x00"
        return sym

    def emit_call(self, e: N.Call, want_dst: bool) -> Val | None:
        spec = BUILTINS.get(e.callee)
        if spec is not None:
            return self.emit_builtin(e, spec, want_dst)

        want = self.sigs.get(e.callee)
        if want is None:
            raise GenError(f"Undefined function {e.callee}", e.line)
        if len(e.args) != want:
            raise GenError(
                f"Function {e.callee} requires {want} arguments, but {len(e.args)} were provided",
                e.line)

        args = tuple(self.as_temp(self.expr(a)) for a in e.args)
        if not want_dst:
            self.emit(Call(None, e.callee, args))
            return None
        t = self.new_tmp()
        self.emit(Call(t, e.callee, args))
        return tmp(t)

    def emit_builtin(self, e: N.Call, spec: tuple[int, bool],
                     want_dst: bool) -> Val | None:
        nargs, has_ret = spec
        if len(e.args) != nargs:
            raise GenError(
                f"{e.callee} requires {nargs} arguments, but {len(e.args)} were provided", e.line)
        if not has_ret and want_dst:
            raise GenError(f"{e.callee} has no return value and cannot be used in an expression", e.line)

        name = e.callee

        if name == "alloc":
            a = e.args[0]
            v = const_value(a, self.consts)
            if v is None:
                raise GenError(
                    "The alloc size must be an integer literal or constant (the stack frame is fixed at function entry)",
                    e.line)
            if v <= 0:
                raise GenError(f"alloc size must be positive, but it is {v}", e.line)
            t = self.new_tmp()
            self.emit(Alloca(t, v))
            return tmp(t)

        if name in ("get64", "get8"):
            base = self.as_temp(self.expr(e.args[0]))
            t = self.new_tmp()
            self.emit(Load(t, base, 0, 8 if name == "get64" else 1))
            return tmp(t)

        if name in ("put64", "put8"):
            base = self.as_temp(self.expr(e.args[0]))
            src = self.expr(e.args[1])
            self.emit(Store(base, 0, src, 8 if name == "put64" else 1))
            return None

        # sys_*: the name without the prefix is the syscall name in the IR
        args = tuple(self.as_temp(self.expr(a)) for a in e.args)
        if has_ret:
            t = self.new_tmp()
            self.emit(Syscall(t, name[4:], args))
            return tmp(t)
        self.emit(Syscall(None, name[4:], args))
        return None

    def logic(self, e: N.Bin, is_and: bool) -> Val:
        """Short-circuit evaluation, with the result normalised to 0/1.

        `a && b`: a is 0 → the result is 0 (b is not evaluated); otherwise the result = (b != 0)
        `a || b`: a is not 0 → the result is 1 (b is not evaluated); otherwise the result = (b != 0)

        Both paths write the same temporary — in SSA that needs a phi, in non-SSA three-address code it
        is two ordinary assignments.
        """
        a = self.as_temp(self.expr(e.a))
        t = self.new_tmp()
        l_yes = self.label()
        l_no = self.label()
        l_end = self.label()
        self.emit(Branch(a, l_yes, l_no))

        self.emit(Label(l_yes))
        if is_and:
            b = self.expr(e.b)
            self.emit(Binop(t, "!=", b, imm(0)))
        else:
            self.emit(Const(t, 1))
        self.emit(Jump(l_end))

        self.emit(Label(l_no))
        if is_and:
            self.emit(Const(t, 0))
        else:
            b = self.expr(e.b)
            self.emit(Binop(t, "!=", b, imm(0)))
        self.emit(Label(l_end))
        return tmp(t)

    # ------------------------------------------------------------ finishing up
    def run(self) -> Func:
        for s in self.fn.body.stmts:
            self.stmt(s)
        # Every function must end with ret. Not to spare the backend work, but so that "the function ran
        # off the end" cannot happen in the IR at all — then the interpreter and the three backends need
        # not invent their own fallbacks (their first versions each did it differently: the backends
        # appended mov rax,0; ret, the interpreter raised an error).
        if not self.terminated():
            self.emit(Ret(None))
        # The function entry anchor: it only means something if there are other labels
        if self.nlab > 1:
            self.body.insert(0, Label("L0"))
        return Func(self.fn.name, len(self.fn.params), self.body)


def unfound_name(e: N.Expr, consts: dict[str, int]) -> str | None:
    """The first identifier name in the expression that is not a constant (to make the diagnostic precise).

    For `const A = B;` reporting "undefined constant B" is far more useful than reporting "not a constant
    expression" — the latter suggests a syntax problem when it is an ordering problem.
    """
    if isinstance(e, N.Var):
        return None if e.name in consts else e.name
    if isinstance(e, N.Bin):
        return unfound_name(e.a, consts) or unfound_name(e.b, consts)
    if isinstance(e, N.Un):
        return unfound_name(e.operand, consts)
    return None


def const_value(e: N.Expr, consts: dict[str, int]) -> int | None:
    """Compile-time evaluation; None means "this is not a constant expression".

    The arithmetic **reuses `ir.interp.apply_binop`** instead of writing a second copy. The compile-time and the
    run-time views of `-7 / 2`, `>>` and overflow must be bit-identical — two implementations will eventually
    diverge, and the divergence shows up as "the constant evaluates to -3 but the run gives -4".
    """
    if isinstance(e, N.IntLit):
        return e.value
    if isinstance(e, N.Var):
        return consts.get(e.name)
    if isinstance(e, N.Bin):
        a = const_value(e.a, consts)
        if a is None:
            return None
        # A short-circuit operator must judge a first: `0 && (1 / 0)` does not divide by zero at run time.
        if e.op == "&&":
            return 0 if a == 0 else (1 if const_value(e.b, consts) else 0)
        if e.op == "||":
            return 1 if a != 0 else (1 if const_value(e.b, consts) else 0)
        b = const_value(e.b, consts)
        if b is None:
            return None
        try:
            return apply_binop(e.op, a, b)
        except IRRuntimeError as ex:
            raise GenError(f"Constant expression evaluation failed: {ex}", e.line)
    if isinstance(e, N.Un):
        v = const_value(e.operand, consts)
        if v is None:
            return None
        if e.op == "-":
            return apply_binop("-", 0, v)
        if e.op == "!":
            return 1 if v == 0 else 0
        if e.op == "~":
            return apply_binop("^", v, -1)
        raise GenError(f"Unary operation {e.op} is not implemented", e.line)
    return None


def compile_program(prog: N.Program) -> Module:
    sigs: dict[str, int] = {}
    for it in prog.items:
        if isinstance(it, N.Const):
            continue
        if it.name in sigs:
            raise GenError(f"Function {it.name} is defined more than once", it.line)
        if it.name in BUILTINS:
            raise GenError(f"{it.name} is a built-in function and cannot be defined", it.line)
        sigs[it.name] = len(it.params)

    # The constants are evaluated in order of appearance. They may only refer to names defined **before** —
    # so a forward reference and a circular reference both land on the same diagnostic, no cycle detection.
    consts: dict[str, int] = {}
    for it in prog.items:
        if not isinstance(it, N.Const):
            continue
        if it.name in consts:
            raise GenError(f"duplicate definition of constant {it.name}", it.line)
        if it.name in sigs:
            raise GenError(f"{it.name} is already a function name and cannot be used as a constant name", it.line)
        if it.name in BUILTINS:
            raise GenError(f"{it.name} is a built-in function and cannot be used as a constant name", it.line)
        bad = unfound_name(it.value, consts)
        if bad is not None:
            raise GenError(f"Undefined constant {bad}", it.line)
        v = const_value(it.value, consts)
        if v is None:
            raise GenError(
                f"The value of constant {it.name} must be a constant expression:"
                f"An integer literal, a defined constant, or an operation between them", it.line)
        consts[it.name] = v

    mod = Module({})
    strtab: dict[bytes, str] = {}
    for it in prog.items:
        if isinstance(it, N.Const):
            continue
        mod.funcs[it.name] = FuncGen(it, sigs, consts, mod, strtab).run()
    return mod


def compile_source(src: str) -> Module:
    return compile_program(parse_source(src))


def main(argv: list[str]) -> int:
    apply_recursion_limit()   # reachable depth is decided by AST_MAX; the default 1000 frames are not enough
    if len(argv) < 2:
        print("Usage: codegen.py <file.zcr> [-o out.ir]", file=sys.stderr)
        return 2
    path = Path(argv[1])
    out = None
    if "-o" in argv:
        out = Path(argv[argv.index("-o") + 1])
    try:
        src = path.read_text(encoding="utf-8")
    except OSError as e:
        print(f"cannot read {path}: {e}", file=sys.stderr)
        return 2

    try:
        text = to_text(compile_source(src))
    except (ParseError,) as e:
        print(f"{path}:{e.line}:{e.col}: syntax error: {e.msg}", file=sys.stderr)
        return 1
    except GenError as e:
        print(f"{path}:{e.line}: semantic error: {e.msg}", file=sys.stderr)
        return 1

    if out:
        out.write_text(text, encoding="utf-8")
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
