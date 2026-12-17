# zincar —— Native, Checked, Reproducible

> **Z**incar **I**s **N**ative, **C**hecked, **A**nd **R**eproducible.
> A small, auditable, self-hosting systems language: no libc, source seed, native code straight out.

The current compiler and assembler are written in Zincar (`.zcr`); their source lives in [`compiler/`](compiler/).
Python is used to bootstrap the toolchain from a frozen source seed and for supporting tools and tests.
Programs compiled by Zincar do not need a Python interpreter to run.

**New to Zincar?** [Install from source and run your first program](docs/quickstart.md).

## Requirements

| Item | Requirement | Notes |
|---|---|---|
| Python | **3.9+** | Standard library only (`struct`/`re`/`hashlib`), **no `pip install`**. 3.9 is the compatibility floor; 3.12 is the default CI target. The bootstrap compiler only needs the frozen seed |
| Host | POSIX sh or Windows x64 | Windows supports source bootstrap, checkout-local installation and native builds; the full POSIX suite requires a POSIX host. |
| `lief` | Optional | Only `tests/macho.zcr` uses it; without it that suite skips and is counted, not red |

> **Freeze policy (from 2026-12)**
>
> The Python backend (`cc/` + `asm0/`) only builds `seed/` (the frozen snapshot) and
> **no longer follows `compiler/`**. Day-to-day work on the language, lowering, backend and assembler happens only in `compiler/`.
>
> The "two implementations, byte-for-byte" referee in older docs is a **pre-freeze** one. After the
> freeze the Python and zincar sides may diverge on the same input; the current referees are: **golden expected
> output + `ir/interp.py` semantic comparison + old `zincar1` behaviour comparison + three-generation hashes**. Details in
> [`ARCHITECTURE.md §2 M2/M6`](ARCHITECTURE.md) and
> [`seed/README.md`](seed/README.md).

Clone it and run `./bin/zincar examples/hello.zcr` directly — a cold build takes about 1 second, and Python only
shows up once, while `.build/` is empty.

`bin/zincar` / `zincarc` detect the host by default: Linux/x86 → `linux-x86_64`,
Apple Silicon → `macos-aarch64`, Intel mac → `macos-x86_64`. So after cloning,
`./bin/zincar examples/hello.zcr` gives you a native executable directly. Only write `--target=` when
crossing targets; prerequisites and details in [`MAC.md`](MAC.md).

Adding `--opt` at compile time enables the optional optimisations: the IR passes after the frontend (constant
propagation / intra-block dead code elimination / small-function inlining / LICM / address induction / function and data dead code elimination), plus whole-function
register allocation on arm64 (values of leaf and non-leaf functions both stay in their home registers, no per-instruction `ldur/stur`).
It is off by default; IR/assembly without `--opt` is byte-identical to the old path; the three-generation hash follows the compiler
source, and `--opt` output gets a separate baseline. `--no-regalloc` / `--no-inline` / `--no-licm` /
`--no-ind` / `--no-dce` each turn off one pass, for A/B debugging (see
[`spec/optimizer.md`](spec/optimizer.md), [`spec/regalloc.md`](spec/regalloc.md)).

`bin/zincar`'s release toolchain is a two-stage build: `seed → ASM → BASE (default) → C1`,
with C1 using the full `--opt`. The assembler is rebuilt before the compiler: the compiler's own `.cas` already exceeds
seed-as's 8192-symbol limit, while as.zcr has only about 2000; `zincar-as` capacity is raised to 16384,
and seed still only assembles sources within its capability. C1 **262,836 B (−11.1%)**, ASM **82,260 B
(−17%)**, assembling about 1.6× faster; BASE stays the default build. The block-level
liveness fix in bootstrap regalloc is in [`spec/regalloc.md §0.4`](spec/regalloc.md).

Narrow scalar globals take their natural width in bytes (`i8/u8/bool` 1B, `i16/u16` 2B, `i32/u32` 4B);
an ELF with two `u8` globals holds only 2 bytes of data. Zero-valued globals go to BSS: on macos-aarch64
`var g = 0` drops from 33,012 B to **16,596 B**,
macos-x86_64 drops from 8,372 B to **4,244 B**, and linux-x86_64 drops from 8,192 B to
**4,096 B**. With globals present, strings `.strN` also go to read-only text; zero-valued globals + strings
no longer occupy a data page on any of the three POSIX targets (`tests/global.zcr` [5/5]).

Narrow integer conversions use the same rules for locals, parameters, return values, globals,
fields and elements. Dynamic values keep the destination's low bits, and `bool` normalizes
nonzero values to 1. Code that relied on out-of-range values surviving in narrow locals or
function interfaces can use `i64`. See the [integer width contract](spec/v0.md#323-integer-width-contract).

Local arrays can be initialized without `unsafe`: `let buf: [1024]u8 = [];` clears the
whole buffer; `let a: [3]i16 = [-12, 5, 30];` supplies the exact elements. These arrays
are frame-backed and assignments alias their storage. Lengths accept compile-time
expressions: given `const CAP = 32;`, `let buf: [2 * CAP + 8]u8 = [];` reserves 72 bytes.
See [the safe echo program](examples/io.zcr) and [typed samples](examples/samples.zcr).

A slice view preserves the element type: assigning `[]i16` to `[]u16` now requires an
explicit `unsafe` context or element-wise conversion. Different widths remain incompatible.

Under `--safe`, a function may not return an address or slice traced to its own `alloc` or local array
or store such an address in a global. The check follows local aliases, address arithmetic,
subslices and arguments to calls with address-like results. See [§3.21](spec/v0.md) for its scope.

Use `import "path.zcr";` to load a named module, and `module_name::symbol` to access its
`pub` declarations. Existing `include` directives still expand source into the shared namespace.
See the [module specification](spec/v0.md#324-modules).

Adding `--safe` enables the **safe subset check**: `alloc`, `get8/get64/put8/put64`,
`ptr(s)`, `sys_read/write/open`, `*T` indexing and member access, integer→pointer, and calls to
`unsafe fn` must all appear in `unsafe { ... }` or an `unsafe fn`. Without
`--safe` behaviour is unchanged (the compiler itself and existing raw programs stay as they are); the check only decides whether something compiles,
it does not change IR/assembly. Details in [`spec/v0.md §3.21`](spec/v0.md),
[`spec/memory-model.md`](spec/memory-model.md).

## 0. Current state

`seed0/hello` is rebuilt from text and then runs:

```
$ python3 seed0/build.py
$ ./seed0/hello
hello, world
$ ls -l seed0/hello
-rwxr-xr-x  164 bytes
```

It is a static ELF64 of only 164 bytes, with no libc, no dynamic linking and no interpreter.
The kernel maps the file at `0x400000` and jumps straight to `0x400078` to run two syscalls.
The source is in `seed0/hello.hex`, with a comment on every byte.

`asm0` works too: `zincaras` assembles 30 instructions into the same 164 bytes.
After S6 it has a second implementation (`compiler/as.zcr`, written in zincar); before the freeze both sides produced byte-identical
ELF, and after the freeze `compiler/as.zcr` iterates on its own and no longer feeds back into Python.

```
$ bin/zincar test          # S1 (asm0) runs in the serial pre-phase
```

The compiler itself can now compile programs with file I/O:

```
$ ./bin/zincar examples/wc.zcr && ./wc README.md
50044 bytes, 763 lines, 7920 words
$ wc -l -w -c README.md
  763  7920 50044 README.md
```

The same numbers (they grow as this document grows). `wc.zcr` has no line of assembly and no syscall number —
it asks `alloc` for memory, reads bytes with `get8`, and reads files with `sys_open`/`sys_read`.

Size and speed (`bin/zincar run bench/run.zcr -- "$PATH"`, **historical baseline of the pre-freeze Python implementation**; after the freeze use
the numbers zincar itself produces):

| Scenario | Number |
|---|---|
| 3611 lines of source → ELF | 418 ms |
| IR of the same source | 10 400 operations |
| Output | 107 KB |
| Ten million loop iterations (generated code) | 7 ms |
| The same IR through the interpreter | 116 ms |

These numbers do not matter now, but every stage has to be measured again: **regression is not an error, it is information**.

S3 landed seven pieces: IR, lexing, parsing, lowering, backend, loader and driver each have zincar's own implementation.
**The whole compiler has been replaced**, and zincar can compile itself (S4: three generations share the same sha256).

| Layer | Self-hosted implementation | Lines | Comparison method |
|---|---|---|---|
| IR text | `compiler/ir.zcr` + `irprint.zcr` | 1211 + 53 | 8 samples round-trip byte-for-byte + 11 kinds of bad input rejected the same way |
| Lexing | `compiler/lex.zcr` + `lexer.zcr` | 450 + 103 | 23 source files (real + edge) + 15 kinds of bad input + 2000 random differential cases |
| Parsing | `compiler/parser.zcr` + `astdump.zcr` | 784 + 63 | 12 source files (after include expansion) + 25 kinds of bad syntax + 1000 mutation differential cases |
| Lowering | `compiler/codegen.zcr` + `gen.zcr` | 1111 + 46 | 7 samples + compiler compiling itself (8946 lines of IR) + 13 kinds of bad semantics rejected the same way |
| Backend | `compiler/backend.zcr` + `asmprint.zcr` | 671 + 48 | 10 IR samples + 7 full pipelines + backend compiling itself (5463 lines of IR) + 10 kinds of out-of-range rejected the same way |
| Loading | `compiler/loader.zcr` + `flat.zcr` | 429 + 22 | 19 source files expanded byte-for-byte + 7 kinds of shape + 3 kinds of cycle/missing rejected the same way |
| Driver | `compiler/main.zcr` | 86 | both `.zcr` and `--emit=ir` outputs byte-for-byte + line number restoration + **three-generation sha256 identical** |

Libraries and shells are separate because the driver has to include every earlier layer at once, and a file can only hold
one `main`. Every library now comes with a shell that only reads files, calls the library and prints:

| Library | Shell | What the shell does |
|---|---|---|
| `ir.zcr` | `irprint.zcr` | parse → reprint (round-trip check) |
| `lex.zcr` | `lexer.zcr` | scan tokens → dump in canonical format (lexing referee) |
| `parser.zcr` | `astdump.zcr` | build tree → dump in canonical format (parsing referee) |
| `codegen.zcr` | `gen.zcr` | `cc_front()` → print IR (lowering referee) |
| `backend.zcr` | `asmprint.zcr` | parse IR → generate assembly (backend referee) |
| `loader.zcr` | `flat.zcr` | expand includes → output verbatim (loading referee) |
| all of the above | `main.zcr` | read → expand → frontend → backend → stdout (the real product) |

[Experimental hosted C interop](spec/c-abi.md): on Linux and Windows x86-64,
`bin/zincar emit-c-abi` emits a library translation unit with explicit
`extern "C"` and `export "C"` functions (fixed-width integers, void returns, and scoped integer-pointer parameters).
Use an external C toolchain to assemble and link it.

**The multi-backend seam** has landed: `compiler/emit.zcr` dispatches on `--backend=native|llvm`,
every backend consumes the same IR and only emits text. The LLVM backend (opt-in, macos-aarch64 / macos-x86_64) covers
all 13 IR operations: arithmetic, Load/Store, Alloca, Global, data sections and syscall.
`--backend=llvm` emits `.ll`; an external `clang` does optimisation and linking. The default native path,
the bootstrap chain and the baselines do not change by a byte. Across 8 bench cases LLVM -O2 improves
1.5×–5.0× over default native (arm64 median about 2.1×; x86-64 under Rosetta 2.2×–9.6×),
and on arm64 only matrix is slightly slower than native `--opt`;
the cost is builds about 5× slower and output about +2%. Usage, ABI/linking constraints, the mapping table and next steps are in
[`spec/backend.md`](spec/backend.md).

```sh
bin/zincar build app.zcr --backend=llvm -o app          # clang -O0
bin/zincar build app.zcr --opt --backend=llvm -o app    # Zincar pass + clang -O2
bin/zincar build app.zcr --backend=llvm --llvm-O=s -o app  # specify clang -Os independently
```

```
$ ./tests/selfhost.zcr
S3B PASS  (26 items)
$ ./tests/lex.zcr
S3C PASS  (55 items)
$ ./tests/parse.zcr
S3D PASS  (65 items)
$ ./tests/codegen.zcr
S3F PASS  (34 items)
$ ./tests/asm.zcr
S3G PASS  (38 items)
$ ./tests/loader.zcr
S3H PASS  (37 items)
$ ./tests/driver.zcr
S3I PASS  (27 items)
```

**Before the freeze** all seven layers were judged by one rule: **for the same input, either both accept and produce the same solution byte-for-byte, or
both reject with exactly the same position and wording**. Not "the output looks right".

> After 2026-12 this holds only for `seed/` and the pre-freeze reference implementation. The current version of `compiler/`
> deliberately allows divergence from Python; stop using "byte-identical to Python" as the daily acceptance criterion.
> The current referees are the "three kinds of referee" below and `ARCHITECTURE.md §2 M6`.

But "the two implementations agree" cannot answer another question: **what if both implementations are wrong together**. See
"three kinds of referee" below.

Parsing has no natural observation surface — the tree in memory is just integers laid out by offset. So the tree first got
a canonical text form (`cc/front/astdump.py`: parentheses show structure, one node per line,
**no indentation**).

```
(program
(fn fib [n] @4
(block @4
(if @5
(bin < @5
(var-ref n @5)
(int 2 @5))
(block @5
(return @6
(var-ref n @6)))))))
```

The first version was "indent two spaces to show nesting". It worked, but encoding structure into whitespace has three consequences: omit a
child node and the text is still valid (there is no balance to check); move one node one level deeper and every descendant's indentation changes,
so the diff is all noise; at depth 8 that is 16 spaces, and you can only rely on "looks about right". Parentheses are pairing tokens,
**and balance itself is a cheap assertion** — especially important on the zincar side, which streams output and has no whole tree
to look back at. The argument list uses square brackets, so parentheses only mean "one node", and this assertion needs no exception.

After switching to parentheses the indentation stayed a while as decoration, and this round removed it too — decoration is not free: it makes
the size O(nodes × depth): measured, a 10000-level dump took **100 MB**, and the depth bound
`AST_MAX` = 65536 extrapolated by O(d²) is **4 GB**, so the output bursts itself before the guardrail speaks.
The zincar side is more expensive: `ind(d)` calls `write` once per cell, so 2000 levels is 4 million syscalls.
After removing it the same 10000-level input drops to **100 KB**, and on the zincar side 2000 levels drop from 0.66 s to
0.007 s. The depth is not lost — the length of that trailing run of `))))` is the depth; and when a node moves one level deeper its
descendants do not change by a byte, so the diff only hits the node that really changed. This property is pinned by
`tests/capacity.zcr [4/7]` (pins the growth rate and "every line starts with `(`", not the byte count).

Defining an extra format does not buy beauty, it buys **locating power**: when the IR does not match, compare the tree first; if the tree is identical
the problem is in lowering, not in parsing, and the search space is halved immediately.

| Task | zincar (compiled to machine code) | Python version |
|---|---|---|
| IR round trip, 59 KB / 3646 lines | 8.7 ms | 47.5 ms |
| Lexing, 36 KB / 8786 tokens | 9.7 ms | 51.1 ms |
| Lex + parse + dump, 1442 lines after expansion | 10.1 ms | 67.8 ms |
| Assembling, 645 KB / 34163 lines | 68 ms | 372 ms |

The compiler has a few **capacity limits**, all explicit errors, never silent overflow. Before the freeze both implementations used
the same line; after the freeze `compiler/limits.zcr` is the only source for the current implementation, and the Python side freezes historical values only.
Otherwise "the language subset that can be compiled" would again come in two versions:

| Limit | Value | When exceeded |
|---|---|---|
| Single source file | 384 KiB | `file too large (limit 384 KiB)` |
| After include expansion (comments stripped) | 384 KiB / 65536 lines | `source too large after expansion (limit 384 KiB)` |
| Tokens | 32768 | `too many tokens (limit 32768)` |
| AST nodes | 32768 | `too many AST nodes (limit 32768)` |

This is not a design flaw but the inevitable result of "v0 uses fixed arenas and does no malloc". Once there is a growable
allocator these numbers disappear together. Until then, an error beats silent overflow.

### The first thing the two-implementation law bought (history)

> A pre-freeze record. The Python side is no longer maintained after 2026-12; these "comparison found a bug" examples
> explain why two implementations were needed then. The second implementation is now the old `zincar1` / IR interpreter / golden.

Not a theoretical benefit but four real bugs — one of them lay in the S1 assembler for a whole day:

1. **`let` aliasing**: `var i = 1; let st = i; i = 7;` makes `st` become 7 as well —
   codegen "claimed" `i`'s slot for `st`. Same-solution comparison cannot catch it (both sides start from the same wrong IR);
   only a regression that asserts the value directly pinned it down.
2. **Chinese length hand-counted wrong**: the diagnostic prefix `: lex error: ` is 16 bytes, the zincar version wrote 12,
   so the characters after "lex error" got truncated. Random differential testing hit it on the first run — since then every fixed
   string length goes through `zcr_strlen`, no hand counting.
3. **Boundary order**: for input like `"\*=` ("unterminated string + illegal escape"), Python reports at the end
   while zincar reports as soon as it scans it. The rule must be unique; changed so both decide when they scan the escape.
4. **The assembler treats `;` inside strings as a comment** (the most expensive one). `asm0/zincaras.py` strips comments
   with `line.split(';', 1)[0]`, which does not know quotes. So `.ascii ";"` got cut in half,
   and `"` both "starts with a quote" and "ends with a quote", so validation passed — unescaping produced an empty string,
   the string **silently vanished** from the data section, and every label after it was off by one.

   It lay there for a whole day, because nobody uses `";"` as data when writing an assembler. Only when the parser's error
   message happened to contain a `";"` string did `zincar-ast` start rejecting every `;`. The symptom looked like
   "the compiler does not know semicolons"; the root cause was in S1.

Items 2 and 3 were hit by random strings, item 4 by "actually using it". So both differ
(`tools/lexdiff.py`, `tools/parsediff.py`) went into the formal tests: fixed seed,
reproducible failure.

### The fifth bug exposed a hole in the test system

```
$ zcr_putn(0 - 9223372036854775807 - 1)
machine code: -
interpreter: -
```

Inside `zcr_putn`, `m = 0 - m` overflows back to itself for the i64 minimum, the bit-extraction loop never runs even once,
and it prints only a minus sign. **And the interpreter is wrong in exactly the same way** — because both paths execute the same
zincar source, and comparison gives you a wall of green.

Before the freeze, comparison verified "do the two implementations agree", not "is the implementation right". If the spec has a hole,
both implementations fall in hand in hand. So a third kind of referee was added:

| Referee | Compared against | Finds | Script |
|---|---|---|---|
| golden | yesterday's self / frozen expected output | regressions | `tests/front.zcr` `[1/6]`, golden after the freeze |
| comparison | pre-freeze Python / post-freeze old `zincar1` | divergence, ambiguity | `tests/lex.zcr`, `tests/parse.zcr`, old-compiler A/B |
| **hand calculation** | **arithmetic itself / IR interpreter** | **being wrong together** | `tests/semantics.zcr`, `ir/interp.py` |

The expected values in `tests/semantics.zcr` are all hand-written constants: i64 bounds, wrapping, division truncating toward zero,
arithmetic shift right, and a 64-bit result crossing stdout. Four cases, each running machine code and interpreter.

### The sixth: every diagnostic position is shifted

```
$ nl -ba /tmp/line.zcr | sed -n 4p
     4	    let x = ;
$ ./zincarc /tmp/line.zcr
/tmp/line.zcr:165:13: syntax error: expected expression...
```

Expanding `include "$RT"` inserts more than 160 lines up front, after which every line number is shifted. And
`include "$RT"` is the standard idiom — meaning everyone's error positions are wrong.

The root cause was the loader doing plain text concatenation with no line mapping. Now `expand()` returns **per line**
`(text, source file, source line)`, and the `Source.str` subclass carries that table and looks it up when reporting:

```
$ ./zincarc /tmp/line.zcr
/tmp/line.zcr:4:13: syntax error: expected expression, got ";"
$ ./zincarc /tmp/outer.zcr          # the error is in the included lib.zcr
/tmp/lib.zcr:2:16: syntax error: expected expression, got ";"
```

The mapping must be recorded at the moment of expansion. Reconstructing "which lines came from which file" from the text afterwards
is reimplementing the include rules — that is two sources of truth.

### Three more fixed along the way

The same self-review turned up three more that "looked usable":

| Problem | Symptom | Fix |
|---|---|---|
| `zcr_readfile` reads only once | `read` may short-read, so a single call silently reads less on pipes/network filesystems; and "read the full cap" is treated as "too large", so a file of exactly cap bytes is a false positive | loop until EOF, then probe one more byte to tell the two cases apart |
| interpreter `print(r)` | the interpreter's stdout = program output + one extra number, while machine code's stdout is only program output. The two implementations define "output" differently | `main` returns the process exit code (`sys.exit`), matching the backend's `_start` |
| cyclic include goes silent | when A includes B and B includes A, `seen` dedup swallows it as "already expanded" and the error is "no functions in file" | `seen` handles diamonds, `stack` handles cycles, and a cycle is reported before expansion |

The second one is worth calling out: it made every comparison script rest on "the test knows which channel to look at".
Once a program's output does not end with a newline, the two numbers stick together — the test passes, but for the
wrong reason. Now `stdout` belongs to the program and the exit code to the return value; each channel does its job.

### The seventh: same verdict, different words

Three gaps in the criteria, all "tests all green, contract already broken":

| Gap | Why the tests missed it | Fix |
|---|---|---|
| Prefix divergence: Python always `error: `, zincar layered `lex/parse/semantic error: ` | tests `grep` for the keyword, and both spellings contain "error" | both sides use the same layering, tests switched to `cmp` on whole lines |
| The 256 KiB limit exists only in zincar | no over-limit case, `grep 262144 cc/` was empty | Python gets the same line, plus 262144 / 262145 boundary cases |
| File names get resolved to absolute paths | existing cases all pass absolute paths | switch to textual normalisation (`.` / `..`) and add relative-path cases |

Tightening it turned 13 items red at once and caught 5 zincar-side messages that "omit fields": `use var to modify`
was missing the variable name, read-only parameters were called "it" instead of by name, argument counts did not say "needs / given",
and `alloc(0)` did not say "here is 0". All of those passed grep at the time — exactly the sample of "same verdict, different words".
and `alloc(0)` did not say "here is 0". All of those passed grep at the time — exactly the sample of "same verdict, different words".

The cost is that diagnostics went from "write whatever" to a contract: before the freeze changing one word meant changing both implementations and
`spec/v0.md §7`; **after the freeze only `compiler/` and the spec change, the Python side no longer follows**.
The benefit is that error messages no longer come in two versions, and the **accept set** is pinned too — a 260 KiB
source will not pass one implementation and be rejected by the other.

**That debt is paid off**: every capacity limit converges into one file, `compiler/limits.zcr`, defined with `const`,
computed with expressions where possible (`SRC_BUF = SRC_MAX + 1`, `LD_ARENA = SRC_MAX + 65536*8*2 + …`).
It hangs under `diag.zcr` — almost every `.zcr` includes diag.zcr, so one edge lets every file
see the same numbers without writing the include seven times.

There is one rule: **will a second file use it**. If yes, put it in `limits.zcr`; if not, write it at
the top of this file (`backend.zcr`'s slot table and output buffer, `as.zcr`'s ELF image).

The table below records the historical limits at the time of this consolidation,
not the live compiler's limits. The compiler loader and lexer grow on demand;
source-only CI still measures them against the preceding producer's fixed envelope.

| Limit | Value | Name |
|---|---|---|
| Single source file / expansion total (comments stripped) | 384 KiB | `SRC_MAX` |
| IR text | 6 MiB | `IR_TEXT_MAX` (= 16 × `SRC_MAX`) |
| IR per-line tokens / per-instruction arguments | 1024 / 512 | `IR_TOK_MAX` / `IR_ARGS_MAX` |
| Lines after expansion | 65536 | `LINES_MAX` |
| Tokens / AST nodes | 65536 each | `TOK_MAX` / `AST_MAX` |
| Variables per function / scopes / loop nesting | 512 / 64 / 32 | `VARS_MAX` / `SCOPES_MAX` / `LOOPS_MAX` |
| Total functions / temp values | 1024 / 32768 | `FNS_MAX` / `TMP_MAX` |
| String name / value record | 32 KiB / 1 MiB | `SYM_BYTES` / `VBUF_BYTES` |
| Generated IR labels | 16,384 | `LAB_MAX`; distinct from the assembler symbol table |
| Constant table / globals | 256 / 256 | `CONSTS_MAX` / `GLOBALS_MAX` |
| Include file count / nesting / path segments | 512 | `INC_MAX` |
| Path length | 1 KiB | `PATH_MAX` |
| IR arena (shared by four shells) | 48 MiB | `IR_ARENA` (= 8 × `IR_TEXT_MAX`) |
| loader arena | 1515520 | `LD_ARENA` |
| Backend slot table / output buffer | 8192 / 64 KiB | `VAL_MAX` / `OUT_BUF` (`backend.zcr`) |
| Assembler input / image | 4 MiB / 6291576 | `ASM_SRC` / `ASM_IMG` (`as.zcr`) |

The live native assembler grows its symbol table on demand. It has no default
symbol-count or bucket-memory budget; checked byte arithmetic, allocator failure,
and the separate 4 MiB assembly input limit still apply. To request a deterministic
limit, pass `--symbol-memory-budget=BYTES` to `zincar-as`. This counts requested
symbol bucket bytes, including simultaneous old and new buckets during a resize.
It does not include OS page rounding, other assembler buffers, or total process
RSS. In `--capacity-report`, `symbol_slots` is the number of distinct definitions,
`symbol_bucket_bytes` is the final requested bucket size, and
`symbol_peak_bucket_bytes` is the maximum simultaneous requested size. Only the
last row shows a ceiling when a caller supplies a budget.

Converging them caught two kinds of legacy debt, neither a wrong number but **inconsistent wording**:

- `asmprint.zcr` / `irprint.zcr` had an input limit of 262143 (the old `cap - 1`),
  while the spec says 262144. The same "text input limit" was one byte short in both shells.
- `codegen.zcr`'s state block comment said "signature 256 × 32", "label name area 128 KiB",
  "value record 1 MiB", while the code had long been 1024 / 64 KiB / 512 KiB. A human computing bounds from the comment
  makes exactly the most dangerous mistake with fixed-size arrays. Comments and code now share one source.

**IR text has split from `SRC_MAX`** (`IR_TEXT_MAX = 16 × SRC_MAX` = 6 MiB).
The reason is measured: the highest observed expansion ratio is **11.65×** (binary chains `a+a+…`), and one
262023-byte legal source produces 3052777 bytes of IR (11.65×). Sharing `SRC_MAX` means the self-hosted compiler
can produce IR its own IR reader cannot read back — the bootstrap chain cannot bite itself. The arena was raised in step to
48 MiB (measured structures are 6.53× the text, with an 8× margin).

**Argument counts are the same story**. Three layers each guessing a number (frontend unlimited / IR reader 16 / backend 6)
caused the same measured harm: the self-hosted compiler produces 17-argument IR its own IR reader cannot read back.
Now the IR layer derives it from `IR_TOK_MAX` (512), and the backend implements SysV stack arguments with no limit.

Capacity is not free. The self-hosted driver holds six buffers at once (source, expanded text, tokens,
AST, IR, assembly) and `alloc` totals about 12 MB — more than the kernel's default 8 MB stack. So
`_start` mmaps 256 MiB itself for the stack (`STACK_BYTES = AST_MAX × 4096`, derived from `limits.zcr`,
not guessed): "not enough" shows up as a clear error instead of a segfault. The high-water mark on `halloc`
(`ir.zcr`'s +112) is the same idea applied to arenas.

On the stack it is `alloc`, on arenas it is `halloc`. Both lines have limits and both report explicitly.

## 1. Naming conventions

| Object | Name | Notes |
|---|---|---|
| Language | **zincar** | lower case, pronounced "ZIN-car"; Zincar Is Native, Checked, And Reproducible |
| Source file | `*.zcr` | `.c` is taken by C; `.zcr` is short and does not collide |
| Compiler | `zincarc` | `zincarc hello.zcr -o hello` |
| Assembler | `zincaras` | assembles `.cas` files |
| Linker | `zincarld` | emits ELF |
| Driver | `zincar` | `zincar build` works (`bin/zincar`); `run` / `fmt` not implemented |
| Stage artifacts | `zincar0` `zincar1` `zincar2` | the n-th generation bootstrap compiler |
| Standard library | `ce` | `use ce;` in source, or built in directly |

**Why not use `.c` as the extension**: `.c` belongs to C; grabbing it leaves you stuck in everyone else's toolchains.
`.zcr` is two letters, the same typing cost as `.c`.

## 2. Four hard constraints

| Constraint | Meaning | Cost of violating it |
|---|---|---|
| **freestanding** | five at the language level: `read` / `write` / `open` / `close` / `exit`; the artifact entry also calls `mmap` once to open its own stack | once libc creeps in it is parasitism, not bootstrap |
| **deterministic output** | the same input must produce the same bytes | byte comparison never passes, S4 cannot pass |
| **exact integer semantics** | overflow, shifts and division are written into the spec | bootstrapping produces ghost stories of "right on the host, wrong under your own compiler" |
| **replaceable layers** | every layer has a clear upper bound on replacement cost | when a layer becomes "too scary to touch", the project is dead |

The first three are **correctness** constraints, the fourth is a **survival** constraint — the former decide whether it runs, the latter how long it lives.
The fourth is defined by `ARCHITECTURE.md`, declared in `layers.toml`, and enforced by `tools/archcheck.zcr`:

```sh
./bin/zincar run --native tools/archcheck.zcr -- layers.toml $(find cc ir limits asm0 tests -name '*.py')  # no pass, no merge
```

## 3. Stage table

| Stage | Artifact | Written in | Acceptance criterion |
|---|---|---|---|
| **S0** | `seed` 164B ELF | hand-written hex | prints hello ✅ |
| **S1** | `zincaras` assembler | Python (track B) | hello.cas **byte-identical** to seed ✅ |
| **S2a** | `ir` intermediate representation | Python | lossless round trip + interpreted execution, 12 contract tests ✅ |
| **S2b** | frontend `.zcr → IR` | Python | compiled output **byte-identical** to hand-written IR, 21 contract tests ✅ |
| **S2c** | backend `IR → .cas` | Python | compared one-to-one with the interpreter, three paths agree ✅ |
| **S3a** | runtime primitives | — | `Alloca` / data sections / `syscall` land; `wc.zcr` gives the same numbers as the system `wc` ✅ |
| **S3b** | `compiler/ir.zcr` | zincar | IR text round-trips losslessly; 26 dual-implementation comparisons (agree + reject alike + capacity bounds) ✅ |
| **S3c** | `compiler/lex.zcr` | zincar | token dumps byte-identical; 53 dual-implementation comparisons + 2000 random differential cases ✅ |
| **S3d** | `compiler/parser.zcr` | zincar | AST dumps byte-identical; 62 dual-implementation comparisons (including 25 kinds of bad syntax) + 1000 mutation differential cases ✅ |
| **S3e** | semantic contract | zincar | hand-written expected values: i64 bounds / wrapping / truncating division / arithmetic shift right, 4 items ✅ |
| **S3f** | `compiler/codegen.zcr` | zincar | IR text byte-identical; 27 items (including 13 kinds of bad semantics rejected the same way, compiler compiling itself) ✅ |
| **S3g** | `compiler/backend.zcr` | zincar | assembly text byte-identical; 38 items (including 10 kinds of out-of-range rejected the same way, backend compiling itself, end-to-end run) ✅ |
| **S3h** | `compiler/loader.zcr` | zincar | include expansion byte-identical; 37 items (including 7 kinds of shape, 3 kinds of cycle/missing rejected the same way, `..` going up a level) ✅ |
| **S3i** | `compiler/main.zcr` | zincar | artifacts byte-identical + line number restoration; 27 items ✅ |
| **S3j** | `tools/mkexe.zcr` | zincar | the native build driver: staleness over the include closure, tool metadata and target, compiler and assembler through `sys_create`+`dup2`+`execve`, atomic rename, old artifact preserved on build failure; 60 items ✅ |
| **S3** | `zincarc` bootstrap | zincar itself | zincar1 builds zincar2, zincar2 builds zincar3 ✅ |
| **S4** | determinism check | — | `sha256(zincar1) == sha256(zincar2) == sha256(zincar3)` ✅ (note: identical hashes only prove determinism, not cleanliness — see `ARCHITECTURE.md` M6) |
| **S5a** | standard library layering | zincar | `rt`/`lib` separation + short-write fix; 10 invariant checks ✅ |
| **S5b** | `const` compile-time constants | zincar | top-level declarations + compile-time evaluation; 9 items (AST / IR / rejection / semantics) ✅ |
| **S5c** | syscall allowlist | — | closed set: anything beyond the five names is rejected the same way, diagnostics byte-identical; spec / frontend / both backends share one table in four places; 10 items ✅ |
| **S5d** | data abstractions | zincar | region-backed `strbuf` / `vec` / `map` / `path`; fixed capacity, safe façade, borrowed keys; 51 items ✅ |
| **S5e** | environment | zincar | borrowed read-only `env_count` / `env_get` / `env_has` over the entry stack; 10 items ✅ |
| **S5f** | buffered writer | zincar | caller-owned `[]u8` writer, flush/byte/bytes/str/num; 9 items ✅ |
| **S5h** | slice I/O | zincar | `lib/sliceio.zcr`: `io_read` / `io_write` / `io_write_all` take `[]u8`; a `--safe` echo example, short read/write and error returns; 12 items ✅ |
| **S5i** | file metadata | zincar | `sys_stat` (normalized 32-byte record) + `lib/stat.zcr` (`st_mode`/`st_size`/`st_mtime`/`st_nsec`/`is_dir`/`is_file`); a `--safe` caller, regular file/directory/missing; 14 items ✅ |
| **S5j** | directory listing | zincar | `sys_getdents` (packed `[namelen][type][name][NUL]` stream) + `lib/dir.zcr` handle; a `--safe` caller, raw stream and handle API; 15 items ✅ |
| **S5k** | current directory | zincar | `sys_getcwd` (absolute path + NUL, one 1024-byte buffer rule on every target) + `lib/cwd.zcr` (`cw_get`/`cw_str`); a `--safe` caller, raw call and facade; 10 items ✅ |
| **S5l** | whole-file writes | zincar | `sys_create` (create-or-truncate, write-only; Linux `creat`, macOS `open` with `O_CREAT`) + `lib/file.zcr` (`fl_put`/`fl_put_str`, `FILE_READ`/`FILE_RUN`); a `--safe` caller, raw call, truncation, mode, failures; 20 items ✅ |
| **S5m** | file reads and rename | zincar | `sys_rename` (POSIX rename, same syscall on both targets) + `fl_get`/`fl_move` in `lib/file.zcr`; a `--safe` caller, move, replacement, failures, whole-file read with the `-34` fit rule; 26 items ✅ |
| **S5** | standard library | zincar | strings, memory, files, argument parsing (see [`spec/stdlib.md`](spec/stdlib.md)) |
| **S6a** | `compiler/as.zcr` assembler | zincar | the same `.cas` produces a byte-identical ELF; 19 items (including the compiler compiling itself) ✅ |
| **S6b** | build entry `bin/zincar` | shell (about 30 lines) | one command produces an executable; artifact **byte-identical** to the two-stage build; 12 items ✅ |
| **S7** | minimal ecosystem | zincar | shell + editor + package manager, enough to write code in this environment |
| **S8a** | target abstraction (early) | — | `--target` becomes an explicit input; user entry detects the host by default, low-level tools stay on linux; unknown targets rejected the same way; eight-dimension platform table; 9 items ✅ |
| **S9** | capacity guardrails | — | crashes become diagnostics (33-level loop / 65000-level depth); parser switched to precedence climbing, so depth is no longer a stack wall; stack derived from `AST_MAX`; 13 items ✅ |
| **S8b** | second target | zincar | Mach-O x86-64 ✅ (real machine + bootstrap); macos-aarch64 ✅ (two backends + dynamic Mach-O + zincar-as AArch64 encoder + three-generation bootstrap) |
| **S10** | frozen seed `seed/` | zincar | Python only builds `seed/`, after which the whole chain does not need it; cross-generation builds + three-generation hash convergence; 8 items ✅ |

**The watershed is S4.** Before it you are building tools; after it you build things with tools.

## 4. Two-track strategy (the most important engineering decision)

Going from 164 bytes to a usable compiler leaves a long dead zone in between: a purely self-hosted route is so slow people give up.
So two tracks run in parallel:

**Track A (trust track)** — no compromise, the final deliverable
```
seed(164B) → hex0(hand-written) → zincaras(written in machine code) → cc0(written in assembly) → zincarc
```
Every link can be audited by eye, and in the end proves "the whole chain needs no off-the-shelf tool".

**Track B (efficiency track)** — **frozen into `seed/`**
```
zincaras and zincarc written in Python: they only build seed/, no longer follow compiler/
```

Track B's historical job is done: it took `compiler/` from zero to self-hosting. **From 2026-12 track B no longer
takes part in day-to-day work**; `cc/` and `asm0/` are used only when `seed/` is rebaselined or suspected of contamination.
New language features, backend optimisations and assembler changes all go through track A (zincar itself).

> Do not reject track B for "purity". bootstrappable.org itself used `nasm` to generate hex0 first.
> But after the freeze, do not refuse to change zincar in order to "keep both sides in step" — the reference implementation has retired into a snapshot.

## 5. The zincar language — V0 spec

> **The current implementation is in [`spec/v0.md`](spec/v0.md)**: the runtime is still a single `i64`. From **S5-a**
> you can write type annotations; from **S5-b** you can write `p[i]` (1, 2, 4 or 8 bytes per element);
> from **S5-c** you can write `struct` and member access `p.f` (scalar, pointer or slice fields); from **v0.4**
> there is `for (init; cond; step)`, `switch` (no fallthrough), generic `[]T`
> (all scalar element widths), range slices `s[a..b]`, `ptr(s)`; local variable types can mostly be **inferred** (the result of `alloc` still needs an explicit
> element type). Slices can be return types; from **v0.5** there is a top-level `var` (scalar globals with static initial values). Annotations are checked against initializers, reassignments, stores, returns and
> typed arguments where strings are involved; general cross-type checking is still open.
> The text below is the **target shape**.
>
> The spec is the referee: when code conflicts with it, change the code, unless an edition change is explicitly recorded.

For a complete example of signed 16-bit samples, a 32-bit field and zero-copy views, see
[`examples/samples.zcr`](examples/samples.zcr). `./bin/zincar run --native examples/samples.zcr` returns 42.

Deliberately tiny, just enough to express the compiler itself.

```
// struct
struct Vec { ptr: *u8, len: i64, cap: i64 }

// function
fn push(v: *Vec, b: u8) i32 {
    if v.len == v.cap {
        let n = grow(v, v.cap * 2);
        if n != 0 { return n; }
    }
    v.ptr[v.len] = b;
    v.len = v.len + 1;
    return 0;
}

fn main() i32 {
    let x: i64 = 0;
    while x < 10 {
        x = x + 1;
    }
    return 0;
}
```

**Types**: `i8 i16 i32 i64 u8 u16 u32 u64 bool`, `*T`, `[N]T`, `[]T`, `struct`
**Statements**: `let` (immutable) / `var` (mutable), `if/else`, `while`, `for`, `switch`, `return`, `break`, `continue`
**Operators**: arithmetic, bitwise, comparison, `&&` `||` (short-circuit), `!`, assignment
**Literals**: integers, strings, `true` / `false` (just 1 / 0); no `null`, an empty slice is `len(s) == 0`
**Size**: `sizeof(T)` is a compile-time constant (base type / pointer / `[N]T` / `[]T` / struct), usable in `alloc(sizeof(T))` and `const`
**Memory**: `alloc(n)` (literal/constant, in bytes), bump allocator, no GC
**Safety**: under `--safe`, raw operations like `alloc`/`*T`/`ptr`/`get*`/`put*`/`sys_*` must be inside `unsafe { ... }` or `unsafe fn`
**Indexing**: `p[i]` / `p[i] = v` on `[N]T` / `[]T` are bounds-checked (`<file>:<line>: index out of bounds`, exit 1); `*T` is not checked
**Assignment**: `x = v`, `p.f = v`, `p[i] = v`, and general lvalue chains `p.f[i] = v` / `a[i].f = v`
**Slices**: `[]T` is `(ptr, len)`; `s[a..b]` checks `a>=0`, `b>=a`, `b<=len(s)` (`<file>:<line>: slice out of range`); `len(s)` gives the length, `ptr(s)` the address (raw exit); functions can return `[]T` (hidden sret slot), and the result can be indexed / `len` / `ptr` directly
**struct**: fields may be base types, pointers or slices `[]T` (two 8-byte slots); `p.f` is readable and writable, slice fields support indexing / `len` / `ptr` / ranges
**Globals**: top-level `var g = 0;` / `var g: u8 = 1;`, static initial value, scalar (stored at natural width 1/2/4/8 bytes); reads and writes reuse `global/load/store`, and `--safe` does not need `unsafe`

**V0 explicitly does not do**: floating point, `do`, macros, generics,
closures, exceptions, a module system, operator overloading, variadic arguments.

Each one is added after S5 as needed, and before adding it ask: "does the compiler itself need it?"

## 6. Directory layout

### Names and roles

The word `zincar` names several different things; keeping them apart is the point of this section.

| Name | What it is |
|---|---|
| `bin/zincar` | **host bootstrap driver** (Python). This is the `zincar build` / `zincar test` you run; it builds and calls the real tools. It is not the compiler. |
| `compiler/` | the **compiler sources** (`.zcr`): lexer, parser, IR, codegen, both backends, the assembler and the driver |
| `zincarc` | the **Python seed compiler driver**; it only compiles `seed/` |
| `asm0/` | the **Python seed assembler**; it only writes the first generation |
| `seed/` | the **frozen language snapshot** the Python side compiles; day-to-day work never touches it |
| `.build/zincar1`, `.build/zincar-as` | **build artifacts**: stage 1 and its assembler, compiled from `compiler/`. The names stay for cache compatibility; they are outputs, not sources. |
| `.build/jitc.macos-aarch64`, `.build/jit_runner.macos-aarch64`, `.build/jit-tools.json` | **installed JIT tools + version manifest** built by `tools/bootstrap.py --install` on Apple Silicon; read-only at script execution time. |
| `bootstrap/<name>/src/` | **anchors**: immutable source snapshots. Anchors cut before the `compiler/` rename keep `src/zincar`; later ones use `src/compiler`, and the build detects which layout a snapshot has. |

```
zincar/            repository root (the compiler sources are in compiler/)
  zincarc            driver script (.zcr → IR → .cas → ELF / Mach-O)
  bin/zincar test  one-button regression (architecture + five-layer tests + target abstraction + Mach-O packaging + frozen seed)
  ARCHITECTURE.md  architecture contract: six mechanisms (including trust model M6) + anti-pattern list
  layers.toml      dependency direction declarations (machine-read)
  spec/v0.md       language spec, referee for every implementation
  spec/bootstrap.md bootstrap language boundary: curated seed, syntax ladder, incremental divergence, drift comparison
  spec/stdlib.md   standard library admission rules: what goes in rt, what goes in lib, what is not written
  seed0/           seed: hello.hex + hex2bin.py
  asm0/            frozen Python assembler: only used for seed/
  ir/              intermediate representation + printer + interpreter (S2a, frozen semantic reference)
  cc/              frozen seed compiler: only builds seed/, no longer follows compiler/
    main.py        driver: the only layer that sees frontend and backend at once
    front/         lexer → parser → AST → codegen (S2b) + loader (include)
    back/          IR → .cas (S2c)
  compiler/            the only live layer: the self-hosted implementation (pure zincar): ir/lex/parser/codegen/backend/loader/main all done
                   each library gets a shell with only a main (irprint/lexer/astdump/gen/asmprint/flat)
  seed/            frozen bootstrap snapshot: Python only builds here, never touched afterwards (see seed/README.md)
  rt/zcr.zcr         compiler runtime: 17 functions, each with call sites (pure zincar, zero assembly)
  lib/             user standard library: the compiler does not depend on it, included per file
                   (io, sliceio, stat, dir, cwd, file, proc, env, writer, region, vec, strbuf, map, path, tool)
  examples/        hand-written IR + .zcr programs, both samples and test material
  tests/           contract tests (CLI only, no importing internals)
  tools/           archcheck, dump-ast, dump-ir, mkexe (the native build driver)
  bench/           performance baselines (record numbers, prevent unconscious regression)
```

`--target` now has four values: `linux-x86_64`, `macos-x86_64`, `macos-aarch64` and the
**partial** `windows-x86_64`; **the user entry detects the machine by default**, while low-level `zincar1`/`zincar-as`/`asm0`
still use `linux-x86_64` as the deterministic baseline. Windows x86-64 supports source-only verification and installation; a cross-built POSIX kit is also available. The macOS x86-64 one has run under macOS 27 / Apple Silicon (Rosetta):
hello/fib/sum print correct output and correct exit codes, and zincar1 → zincar2 → zincar3 hashes converge.

`macos-aarch64` is native arm64: it has to use dynamic Mach-O (`LC_MAIN` + dyld),
because a static `LC_UNIXTHREAD` is killed outright by macOS 27's ASP. `cc/back/aarch64.py` and
`compiler/backend_arm64.zcr` were the same algorithm as the Python version at freeze time, with byte-identical output;
afterwards only zincar changes, and syncing with Python is no longer required. Writing to disk has two
implementations: `asm0/arm64asm.py` for cold start, and `compiler/as.zcr`'s AArch64 encoder for bootstrap,
byte-identical and neither calls clang. `bin/zincar --target=macos-aarch64` uses
zincar1.aarch64 + zincar-as.aarch64; three-generation bootstrap converges too: zincar1 → zincar2 → zincar3
all have sha256 `670eb727910c29ca…`, and the three generations of assembly text are byte-identical. After cold start the arm64 chain
only uses zincar's own tools, needing neither Python nor clang. Details in
[`spec/platform.md §4.6`](spec/platform.md).

The native `windows-x86_64` target emits PE32+ without a C runtime, SDK or
external linker. In a clean Windows x64 checkout, use native x64 Python
(CI: 3.12) from Command Prompt to build and install the verified tools locally:

```bat
python -I -B tools/bootstrap.py --install
bin\zincar.cmd build examples\hello.zcr -o greeting.exe
greeting.exe
```

No POSIX host, prebuilt Zincar, Python on subsequent builds, or system-wide
installation is needed. Re-run `--install` after changing compiler sources.
Use `--cold` instead for the same verification without installing anything.
A [cross-built POSIX kit](spec/platform.md#471-reproduce-the-source-to-windows-chain)
remains an alternative.
The Windows driver is build-only. POSIX process primitives and the full test
runner are not ported. See [the Windows verification steps and API limits](spec/platform.md#47-windows-x86_64-pe32-win64-abi-and-native-tools).

## 7. What "successful bootstrap" means

Three requirements, all necessary:

```sh
# 1. compile yourself with your own compiler
./zincarc cc/main.zcr -o zincar1

# 2. compile yourself once more with the produced compiler
./zincar1 cc/main.zcr -o zincar2

# 3. the two artifacts are byte-identical
sha256sum zincar1 zincar2    # must match
```

Requirement 3 is the real threshold. If it passes, code generation is deterministic:
it does not depend on hash-table iteration order, temporary file names, or timestamps.

## 8. Known traps (sorted by probability of stepping on them)

1. **Integer semantics**: is right shift arithmetic or logical, which way division rounds, does overflow wrap.
   Write it into the spec first, then write the code.
2. **Struct layout**: field order, padding, alignment. Must be frozen before bootstrap.
3. **Evaluation order**: does `f() + g()` run f or g first? Undefined in C; you must pick one.
4. **Uninitialised memory**: debug builds fill `0xAA`, release builds do not — that makes bugs vanish during bootstrap.
5. **Output determinism**: symbol tables, string pools and jump label numbers must follow appearance order, never hashing.

## 9. Next steps

S3 and S4 are done: **zincar compiled itself, and three generations of binary share the same sha256.**

> The table below is the pre-freeze "transplant" record. After 2026-12 the Python side no longer follows `compiler/`, and the
> "comparison" results here hold only for the historical versions of the time.

| Order | Original file | Lines | Self-hosted implementation | Status |
|---|---|---|---|---|
| 1 | `ir/model.py` | 536 | `compiler/ir.zcr` | ✅ lossless round trip, 26 comparisons |
| 2 | `cc/front/lexer.py` | 201 | `compiler/lex.zcr` | ✅ 53 comparisons + random differential |
| 3 | `cc/front/parser.py` | 347 | `compiler/parser.zcr` | ✅ 62 comparisons + mutation differential |
| 4 | `cc/front/codegen.py` | 483 | `compiler/codegen.zcr` | ✅ 27 comparisons + compiler compiling itself |
| 5 | `cc/back/x86_64.py` | 433 | `compiler/backend.zcr` | ✅ 38 comparisons + backend compiling itself |
| 6 | `cc/front/loader.py` | 137 | `compiler/loader.zcr` | ✅ 33 items, expansion byte-for-byte + line number restoration |
| 7 | `cc/main.py` | 226 | `compiler/main.zcr` | ✅ 27 items, including three-generation sha256 |
| 8 | `asm0/zincaras.py` | 573 | `compiler/as.zcr` | ✅ 19 comparisons + compiler compiling itself |

### How the bootstrap runs

After S6 only **one** Python step remains in the bootstrap chain: linking `zincar1` and `zincar-as` out.
Every generation after that is done by zincar's own tools.

After S10 even that one step is constrained: Python builds **`seed/`** (the frozen snapshot), not
`compiler/`. **From 2026-12 this is a hard rule: the Python side is frozen and no longer syncs with `compiler/`.**

The day-to-day loop therefore becomes:

```sh
zincar1 compiler/main.zcr > c1.cas        # the current zincar compiles itself (or a cross target)
zincar-as c1.cas > zincar2 && chmod +x zincar2
zincar1 == zincar2                       # determinism, not correctness
```

When changing the backend/assembler you must additionally use: golden expected output, `ir/interp.py` behaviour comparison,
and an A/B against the previous generation `zincar1`. **Running the three-generation hash alone is not enough** — see
the trust anchor update in [`ARCHITECTURE.md §2 M6`](ARCHITECTURE.md). Python only appears when
`seed/` is rebaselined or contamination is suspected.

The standard POSIX flow checks both convergence and example behavior:

```sh
python3 tools/bootstrap.py --cold  # verify from text sources only; discard the outputs
./tools/bootstrap.py              # retain artifacts in .build/bootstrap/<host>/
./tools/bootstrap.py --install    # also write bin/zincar's .build cache
```

**Can the compiler be recovered without any existing Zincar binaries?** Use `--cold`.
It stages only the current source inputs in a fresh directory. Both the command-line
builder and the self-hosted trust suite start at the Python seed, traverse every source
snapshot listed in `bootstrap.lock` and build today's compiler. The check compares their
seed and unoptimized compiler/assembler pairs byte-for-byte, checks three generations,
and runs examples built with the final generation. It does not install anything.

This is a separate check from `./bin/zincar test --trust --strict`; run both before merging.
The complete sequence, including the macOS arm64 compatibility step, is in
[the bootstrap specification](spec/bootstrap.md). `seed0/hello` is a separate
ELF demonstration, not an input to the compiler.

`--target=macos-x86_64` also walked the same chain on macOS 27: zincar1 → zincar2 →
zincar3 all have sha256 `97c155045bfb7f74…`, and the artifact runs directly (Apple Silicon via
Rosetta). It is independent of the Linux chain; different hashes per target are by design, not divergence.

Why the compiler prints its artifact to stdout instead of writing `-o file` itself: redirection (or
`bin/zincar`) already decides where the bytes land, so the compiler keeps one output contract and no
artifact-mode logic. When this was decided the language had no create primitive, so it was forced; since
S5l `sys_create` exists (`lib/file.zcr` writes whole files) it is a choice, not a limitation.
The name set is not a verbal agreement either: `tests/syscalls.zcr` watches the spec, the IR check, the
interpreter and the two backend number tables (five places), and any extra name (or `sys_open` with a
third argument) turns red.

Another decision from the same root: `_start` mmaps 256 MiB itself for the stack (see `cc/back/x86_64.py` and
`compiler/backend.zcr`). The kernel defaults to 8 MiB, while the self-hosted `zincar1` has to hold source,
expanded text, tokens, AST, IR and assembly — six buffers, about 12 MiB measured. Rather than making every user remember
`ulimit -s`, switch the stack at the entry to memory you opened yourself — Go/Rust do not rely on the kernel default stack.
The size is derived from `limits.zcr`'s `STACK_BYTES` (`AST_MAX × 4096`), and both backends read
the same one instead of each writing an integer. `mmap` is not on the language allowlist: it only appears in the generated
`_start`, and users cannot write it.

**The stack size is derived from `AST_MAX`, not guessed as an integer.** Tree traversal (`gen_expr` /
`ast_dump`) is **post-order** recursion: it descends to full depth first, and only allocates value records and touches the guardrail on the way back.
So the stack must survive `AST_MAX` levels before the guardrail gets a chance to speak. Measured at about 1.4 KB per frame — the old
32 MiB only reached 23000 levels, while the guardrail triggers at 22000, only 5% away. Now it is
`STACK_BYTES = AST_MAX × 4096` (256 MiB, anonymous mapping paged on demand, RSS counts only touched pages).
Both backends read the same constant from the `limits/` layer instead of each writing an integer.

`limits/` is the new bottom layer (`may_import = []` in `layers.toml`): the frozen Python
side reads `seed/limits.zcr`, the zincar side reads `compiler/limits.zcr`; each sees only its own snapshot.
**It is not a fourth waist** — a waist is defined as "changing it forces others to rewrite", while `limits` changes in one place
and every layer follows automatically. The argument is in
[`ARCHITECTURE.md §2 M1`](ARCHITECTURE.md).

### What comes next

The stdlib admission rules of S5 turned into four things: `rt` / `lib` separation (S5a), compile-time constants
(S5b), the closed syscall allowlist (S5c), and the region-backed data abstractions `strbuf`/`vec`/`map`/`path`
(S5d), env (S5e), writer (S5f) and whole-file writes (S5l), see [`spec/stdlib.md`](spec/stdlib.md) and
`spec/v0.md §3.11`). What remains is argument parsing and buffered output, and the toolchain half of the
driver. The primitives a native driver needs (`cwd`, `stat`, directory listing, create, rename, clock) are
worked out in [`spec/primitives.md`](spec/primitives.md): all but the clock landed as names in the closed
table, and [`tools/mkexe.zcr`](tools/mkexe.zcr) now builds one artifact with them. It checks the
include closure and a per-artifact `.mkexe` stamp for the compiler, assembler and target,
redirects tool output, and atomically replaces the executable — and before adding anything ask "does the compiler itself
need it".

For native builds, `bin/zincar build` prepares the host toolchain and delegates compilation,
assembly and output publication to the cached `mkexe`. The driver records reusable file
outputs in adjacent `<out>.mkexe` stamps. The cache key includes `--opt`, `--safe` and `--stack`.
With `-o -`, the wrapper streams the driver's temporary image to stdout.
On macOS arm64, `bin/zincar run ./script.zcr -- [args...]` is the single-file temporary-script
path: it compiles the same frontend/IR with the native AArch64 backend through the installed
`compiler/jitc.zcr` tool into a compact relocatable code/data image (never a Mach-O file), and the
installed `tools/jit_runner.c` execution process maps it with `MAP_JIT`, resolves symbols, patches
the A64 PAGE/PAGEOFF relocations, switches the code page from write to read/execute with
instruction-cache invalidation, and calls `_start`. The toolchain creates or updates no
`.build` cache, temporary file or executable during this run; the script itself may still read and
write user files. A bare `zincar run` is reserved for a future project mode and is currently
rejected; it does not inspect a project manifest. See [installed single-file JIT run](docs/jit-run.md)
for the command contract and migration guide.

Installation (`python3 tools/bootstrap.py --install`) builds and version-pairs the installed
compiler, assembler, `jitc` and `jit_runner` under `.build/` together with
`.build/jit-tools.json`. The launcher reads only that installed layout, validates the source
version and tool hashes, and never builds tools or falls back to writing at script runtime. Missing
or mismatched tools fail clearly and point to source installation. Legacy native build-and-run
remains explicit as `zincar run --native [file] -- [args...]` (or `zincar build` then execute).
Linux and Windows do not implement JIT in this stage: `zincar run` refuses without writing there
unless the user explicitly chooses `--native` or `build`.

Ordinary native executables reserve **32 MiB of virtual stack**, with pages committed on
demand. This is not 32 MiB of resident memory. For large local arrays or deep calls,
choose an explicit reserve from 1 to 1024 MiB, or use the compiler profile (currently
320 MiB, for self-hosting tools):

```sh
./bin/zincar build src/main.zcr --stack=48MiB -o app
./bin/zincar run --native src/main.zcr --stack=48MiB -- args
./bin/zincar build compiler/main.zcr --stack=compiler -o zincar1
```

From the Windows checkout use `bin\zincar.cmd build src\main.zcr --stack 48MiB -o app.exe`.
PE32+ still commits 64 KiB initially. This flag is for the live native backend only,
not `check`, LLVM, or the frozen reference tools.

Stack sizing is explicit: compiler helper programs such as `compiler/gen.zcr`,
`compiler/irprint.zcr` and `compiler/asmprint.zcr` place a 64 MiB IR arena on the
stack and must be built with `--stack=compiler`. The driver does not infer stack
needs from the source name. Use `bin/zincar stack-report src/main.zcr --opt` to
inspect the final layout and its known/unknown bounds. An explicit stack reserve is
rejected before assembly if an unconditional native entry path demonstrably exceeds
it. See [native stack accounting](spec/native-stack.md). On POSIX the private mapping
does not have a guard page;
exceeding the selected reserve is unsupported. A build or run that happens to touch
an adjacent mapping is not evidence that the reserve is sufficient.

The old form is unchanged, with cargo-style subcommands added:

```sh
./bin/zincar examples/hello.zcr        # equivalent to build
./bin/zincar build [file] [--opt] [-o out] [--target=T]
./bin/zincar run <file.zcr> [--opt] [--safe] -- [args...]  # single-file JIT, macOS arm64
./bin/zincar run --native [file] -- [args...]             # legacy native build then exec
./bin/zincar check [file]              # run the frontend only
./bin/zincar test  [suite...] [-j N] [--list] [--trust]   # --trust: also run the S10 seed chain
```

For apps outside this checkout, see [Working outside the Zincar checkout](docs/external-projects.md).

Omitting `file` searches upwards for `zincar.pkg`, then falls back to `src/main.zcr`. The manifest is line-based
`key = value` and recognises only `name / entry / opt / target / out`:

```ini
name  = hello
entry = src/main.zcr
opt   = true
```

`zincar run --native` puts native artifacts in `.build/run/` and does not pollute the cwd; the
single-file JIT `zincar run <file>` writes no artifact or cache; `zincar test` currently delegates to
`tests/runner.zcr` (optional suites, `-j`, `--update`, `--strict`, `--trust`), which now runs entirely in Zincar.

The release tool cache is incremental: a stale tool is rebuilt by the **previous cached
generation** (Tₙ → Tₙ₊₁); the anchor chain is the cold-start floor and the verified path
(`--bootstrap=anchor`, or `zincar rebootstrap` to discard a suspect cache). The **test
toolchain** stays anchored: it is the calibration reference the suites' goldens are built
against, so it does not drift with the incremental builds. The independent evidence is
`bin/zincar test --trust`, which runs S10 (seed → anchors → three generations); CI runs it,
a local full run does not (an explicit `test seed` still does).

**Reviewing parser snapshots (Linux/macOS).** The examples, syntax edge cases, diagnostics,
and smaller compiler ASTs still have readable goldens. Large compiler ASTs in
`tests/golden/parse/ast/` use `*.ast.sha256`: one lowercase digest and a trailing LF.
The digest covers every output byte from `zincar-ast` after the usual `zincar-flat`
step, including spacing and newlines; hashing does not normalize or sample the dump.
On a mismatch, `./bin/zincar test --strict parse` prints both digests and the path
of the generated `*.actual.ast` in the run's private temporary directory. Those
dumps are not checked in; reproduce the mismatch locally if the CI scratch
filesystem is unavailable.

The standalone `zincar-ast` reads source to EOF with a growing buffer and allocates syntax
nodes in pinned pages behind a growing directory. Its source size and node count have no fixed
quota. `--expanded` remains accepted for existing scripts. Decoded strings, structure tables,
available memory and recursion stack still have their own limits. The compiler frontend uses the same growing node storage. Lowering has independent resource limits.

To inspect a large AST even when the test passes, run from the checkout root:

```sh
work=$(mktemp -d)
./bin/zincar build compiler/flat.zcr --stack=compiler -o "$work/zincar-flat"
./bin/zincar build compiler/astdump.zcr --stack=compiler -o "$work/zincar-ast"
"$work/zincar-flat" compiler/main.zcr > "$work/main.flat.zcr"
"$work/zincar-ast" "$work/main.flat.zcr" --expanded > "$work/main.zcr.ast"
```

Run the same recipe in the base and candidate checkouts to diff their raw ASTs.
After inspecting an intentional change, `./bin/zincar test --update parse`
refreshes only parser goldens. In a merge, regenerate changed pins from the merged
sources rather than choosing one side's digest. The standalone cold bootstrap,
seed comparison, and convergence checks do not use these pins.

Cached tools are kept per target: `linux-x86_64` uses `.build/zincar1` / `zincar-as`,
`macos-x86_64` uses `.build/zincar1.macos` / `zincar-as.macos`, and `macos-aarch64`
uses `.build/zincar1.aarch64` / `zincar-as.aarch64`. Which one is used by default depends on
`uname -s` and `uname -m`. `windows-x86_64` reuses the host compiler cache and only changes the
backend target. The Windows kit cross-builds the native tools explicitly.

The first run goes: `zincarc` builds `seed/` → `seed1`/`seed-as` → build `compiler/`. Python
appears only in the first step, after which everything is zincar's own tools. A cache hit skips it;
a newer `compiler/*.zcr` or `seed/*.zcr` rebuilds automatically.

Until then, `bin/zincar test` must be all green — it is the regression net for S3/S4/S5. Parallel by default (2× cores,
at most 12 lanes, task-pool scheduling; `-j 1` goes back to serial). For day-to-day work use `bin/zincar test --fast`
(only front/backend/selfhost) or `bin/zincar test --cached` (returns at once if inputs are unchanged);
they do not replace the full run. Test builds are cached in `.cache/zincar-tests/` and invalidated when sources change.
