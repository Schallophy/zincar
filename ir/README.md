# ir/ — the intermediate representation

> This is the waist of zincar. The frontend produces only it, the backend consumes only it, and the two do not know each other.
> If the shape is wrong, both the frontend and the backend go crooked; so it exists before the compiler, and has its own tests.

## 1. Thirteen instructions

There are only thirteen. Before thinking about a fourteenth, ask first: can the existing ones express it? If yes, do not add one.

| Instruction | Text | Rough machine-side correspondence |
|---|---|---|
| `Const` | `t0 = 42` | load an immediate |
| `Copy` | `t0 = t1` | move between registers |
| `Binop` | `t0 = t1 + t2` | `add` / `sub` / `imul` / `idiv` / `and` / `shl` / `cmp`+`setcc` …; `u64.ushr` / `u64.udiv` / `u64.urem` / `u64.ult` use unsigned logical-shift, divide/remainder and less-than |
| `Load` | `t0 = load[t1 + 8]` / `load1[t1 + 0]` | `mov reg, [reg+8]` / `movzx` |
| `Store` | `store[t0 + 8] = t1` / `store1[t0 + 0] = t1` | `mov [reg+8], reg` / `mov [reg], r8` |
| `Label` | `L0:` | record the current position |
| `Jump` | `jmp L0` | `jmp rel32` |
| `Branch` | `br t0, L1, L2` | `test` + `jnz`/`jz` |
| `Call` | `t0 = call f(t1, t2)` | pass arguments + `call` |
| `Ret` | `ret t0` | return value + restore the frame |
| `Alloca` | `t0 = alloca 32` | `lea` to a block in the frame |
| `Global` | `t0 = global .str0` | `mov reg, .str0` (absolute address) |
| `Syscall` | `t0 = syscall write(t1, t2, t3)` | load arguments + `syscall` |

Plus a **module-level** `data` section (not an instruction):

```
data .str0 "hello\n"
```

### Why v0.2 added three kinds

Each of them cannot be expressed by the existing ten:

- `Alloca`: stack allocation is not arithmetic. Any scheme that "pretends with addition" has to know rsp first.
- `Global`: static data is not a constant. The address is decided by the link layout and is not known at compile time.
- `Syscall`: a system call is not a function call. The target is not in the module, and the argument list is fixed by the kernel.

There is only one reason to add them: **without them, zincar cannot write zincar**. This is not an expansion of the feature list,
it is the foundation of self-hosting.

The `width` of `Load` / `Store` (1, 2, 4 or 8 bytes) is a parameter, not a new instruction.
A narrow store writes the low bits. A narrow load zero-extends them; the frontend emits any
sign extension required by the source type. For example, `load2` and `store4` access two
and four bytes respectively.

## 2. One key design: comparison is a value, not a flag

`t0 = t1 < t2` produces `0` or `1` and **sets no flag at all**.

This is the watershed that keeps the IR machine-neutral. Once the IR contains a notion like "a comparison leaves ZF/OF behind",
it can only be used for x86 — aarch64's condition-code model is different, and the interpreter has no flags at all.

The backend is responsible for turning it into `cmp` + `setcc`; the frontend does not need to know that flags exist.

## 3. The text format

```
module := data* func+
data   := "data" SYM STRING
func   := "fn" NAME "(" params ")" ":" inst*
params := ("p" N ("," "p" N)*)?
inst   := NAME ":"                           label
        | "jmp" NAME
        | "br" VAL "," NAME "," NAME
        | "ret" [VAL]
        | "store" [WIDTH] "[" VAL "+" INT "]" "=" VAL
        | ["t" N "="] "call" NAME "(" args ")"
        | ["t" N "="] "syscall" SYSNAME "(" args ")"
        | "t" N "=" rhs
rhs    := VAL | VAL BINOP VAL
        | "load" [WIDTH] "[" VAL "+" INT "]"
        | "alloca" INT
        | "global" SYM
        | "call" NAME "(" args ")"
        | "syscall" SYSNAME "(" args ")"
VAL    := "t" N | "p" N | INT
WIDTH  := "1" | "2" | "4" | "8"   omitted means 8
SYM    := "." NAME            data-section symbol, e.g. .str0
```

Example (`examples/hello.ir`):

```
data .msg "hello, zincar\n"

fn main():
  t0 = global .msg
  t1 = 1
  t2 = 12
  t3 = syscall write(t1, t0, t2)
  t4 = 0
  t5 = syscall exit(t4)
  ret 0
```

## 4. Format rules (not aesthetics, but a contract)

| Rule | Why |
|---|---|
| **No comments** | comments are parsed and dropped, so a round trip cannot restore byte for byte |
| `data` lines do not strip `#` comments | strings may contain `#`, and the compiler itself has to handle text like `#include` |
| labels flush left, instructions indented 2 spaces | the only spelling, otherwise the diff is all noise |
| one blank line between functions | same as above |
| arguments must be `p0..pN-1` consecutive | the argument index is the position in the ABI; a gap means the frontend is wrong |
| **every function ends with `ret` or `jmp`** | otherwise "falling off the end of a function" has two behaviors: the interpreter errors, the backend pads `mov rax,0` |
| exactly one newline at the end | otherwise byte-for-byte `cmp` fails for no reason |

Together, these rules guarantee that `parse → print` **equals the original byte for byte**.
Only when this holds can the `--emit=ir` diff, snapshot tests, and hand-written cases be trusted.

`python3 ir/printer.py <file>` is exactly what guards this invariant.

## 5. Semantics

They must agree with `spec/`. Off by one, and bootstrapping blows up in some corner.

- integers: **64-bit signed, two's complement, wrap on overflow** (not UB, but defined behavior)
- `/` `%`: **truncate toward zero** (C99 semantics); a zero divisor is an **error**, not UB
- `>>`: **arithmetic shift right** (sign-bit fill)
- `u64.ushr`: **logical shift right** of the 64-bit bit pattern (zero fill)
- `u64.udiv` `u64.urem`: unsigned division and remainder of the 64-bit bit patterns;
  a zero divisor is an **error** like `/` `%`
- `u64.ult`: unsigned less-than of the 64-bit bit patterns; returns `0` or `1`
- `f64.sqrt`: unary binary64 square root of the first operand's bit pattern, correctly
  rounded (ties to even); the second operand is ignored, matching `f64.i64`. A negative
  finite, `-inf` or NaN operand yields a quiet NaN whose payload/sign are unspecified,
  like ordinary IEEE arithmetic. It does **not** add a new instruction: it is a Binop
  code point above the f32 registry, so `32..43` (f64) and `44..57` (f32) keep their
  meanings.
- shift amount of `<<` `>>` `u64.ushr`: take the low 6 bits
- comparison result: `0` or `1`
- memory: **little-endian**. `load`/`store` are 8 bytes; `load1`/`store1` are 1 byte,
  read as **zero-extended** to 0..255 (no sign extension — signed bytes are handled by the frontend with subtraction itself)
- `alloca` addresses are **16-byte aligned**, contents uninitialized
- `global` points at bytes in the `data` section; string literals carry their own trailing 0
- `syscall` uses **names**, not numbers: the number is a platform detail (Linux x86-64 `write` is 1,
  AArch64 is 64); looking up the table is the backend's business
- reading an unassigned value: **error**, not UB — this will save you during self-host bootstrapping

## 6. Why not SSA

SSA requires each value to be assigned only once, so a loop variable has to introduce a `phi` node. The cost is that frontend complexity doubles,
while a naive backend does not need `phi` at all.

```
L1:
  t0 = phi(t0_init, t0_body)   ← this does not exist now
  t2 = t1 < p0
```

In `examples/sum.ir`, `t0` and `t1` are assigned repeatedly, which is **deliberately allowed**.

Once there is a real optimizer (local analysis, constant propagation), mechanically turn three-address code into SSA —
that transformation is standard, purely local, and does not require changing the frontend. **Simple first, correct second, optimize last.**

## 7. How to use it

```sh
# execute (main's argument comes from the command line)
python3 ir/interp.py examples/fib.ir 10        # → 55
python3 ir/interp.py examples/sum.ir 100       # → 4950
python3 ir/interp.py examples/hello.ir         # → hello, zincar

# check whether the text format is canonical (lossless round trip)
python3 ir/printer.py examples/fib.ir

# print the normalized IR
python3 ir/printer.py examples/fib.ir --print
```

The interpreter **actually executes**, it does not simulate: `syscall write` calls `os.write`,
`syscall open` really opens a file. That is what makes "the interpreter can run it" meaningful —
it is the same IR implemented on another path, not a toy.

The seven files in `examples/`:

| File | Coverage | main |
|---|---|---|
| `fib.ir` `sum.ir` | recursion+branching / loop+back-jump | takes arguments, to practice argument passing |
| `fib10.ir` `sum10.ir` | same as above, but can be compiled directly into a program | **no arguments** |
| `mem.ir` | memory read/write (v0.1 style, relies on an externally fed buffer) | the argument is the buffer address |
| `hello.ir` | data section + syscall write/exit | no arguments |
| `buf.ir` | alloca + 8/1-byte read/write | no arguments |

Why two sets of fib/sum: the interpreter can take arguments from the command line, but a generated executable has no libc and
cannot get argv, so the no-argument versions are used for comparison. For any new backend, make these seven run correctly first, then talk about anything else.
