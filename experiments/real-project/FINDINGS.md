> **2026-12-13 follow-up**: the §3.1 include path bug is fixed (`compiler/loader.zcr`:
> when the base is empty, `..` is kept and resolved against the real parent directory, instead of being
> silently clamped to the cwd); the regression is at `tests/loader.sh` §6/6. The original record as found is kept below.

# zjq experiment report: writing a real CLI in zincar

Date: 2026-12-13. Repo: the zincar compiler worktree. All artifacts are in
`experiments/real-project/`; `compiler/`, `rt/`, `lib/`, `tests/`, and the other
compiler sources were left untouched.

## 0. Conclusions

- **Project**: `zjq`, reads stdin/files, parses JSON, re-emits pretty/compact, and supports
  `.a[0].b` path queries. The zincar implementation is 887 lines, the C99 reference 838 lines.
- **Differential comparison**: `run_compare.zcr` gets byte-for-byte agreement on all 259 cases (stdout,
  stderr, exit code). Plus a differential fuzz test of **13,800 runs per side** with no differences; the
  20 valid corpus files are also checked against Python `json` as an independent oracle, and all 40 semantic checks pass.
- **One confirmed toolchain bug**: include resolves relative paths against both "how the source file path is
  assembled" and "the current directory", so the same file behaves differently across directories and path
  spellings, even succeeding silently. See §3.1. The compiler was not modified; only a minimal reproduction is left behind.
- **No code-generation errors found**: both the default build and `--opt` pass all differential comparisons and fuzz tests.
- The three most painful language gaps: modules/namespaces with stable include resolution, growable containers
  with an explicit allocator, and sum types (Option/Result/null). See §5.

## 1. The project and how to run it

### 1.1 What it does

`zjq` is a small JSON tool:

```
usage: zjq [-c] [-p] [-q PATH] [FILE]
```

- Pretty by default (2-space indentation), `-c` compact, `-p` explicit pretty; the later
  `-c`/`-p` wins.
- `-q PATH` takes a path. Paths may be `.a.b`, `.a[0].b`, `[0]`, and an empty string or `.` means the root.
  Keys cannot contain `.` or `[`, and empty keys are not addressable yet; that is the boundary of this query subset.
- Omit `FILE` or pass `-` to read stdin; `--` ends option parsing.
- Numbers are emitted as they appear in the input (no i64 truncation, `-0` is not normalized); strings are first
  decoded for `\uXXXX`/surrogate pairs and then re-escaped canonically; duplicate object keys are kept in the output, and a query takes the first.
- Subset: no floats/exponents; lone surrogates are rejected; input is capped at 262144 bytes; nesting is capped at 256.
- Exit codes: 0 success, 1 parse error, 2 usage/read-file/path-syntax error, 3 path not found.

The error text is part of the contract and matches exactly on both sides, for example:

```
zjq: parse error at offset 8: expected ':'
zjq: cannot read corpus/valid/nope.json
zjq: invalid path: .users[
zjq: path not found: .users[9]
```

### 1.2 How to run it

```sh
cd <repo-root>
./bin/zincar experiments/real-project/zjq.zcr --raw -o /tmp/zjq

printf '{"a":[1,{"b":"x"}]}' | /tmp/zjq
printf '{"a":[1,{"b":"x"}]}' | /tmp/zjq -c -q '.a[1].b'

# from the repository root
bin/zincar run experiments/real-project/run_compare.zcr --raw -- "$PATH"            # 259 cases
bin/zincar run experiments/real-project/run_compare.zcr --raw -- --quick "$PATH"    # 247 cases
```

> The build must run from the repo root, using the `experiments/real-project/zjq.zcr` path.
> Running `../../bin/zincar zjq.zcr` inside `experiments/real-project/` fails —
> that is the §3.1 bug. `run_compare.zcr` already handles it for the user.

### 1.3 How the differential comparison works

`run_compare.zcr`:

1. Compiles `zjq.zcr` with zincar and `ref.c` with `cc -O2 -std=c99`;
2. Runs each of the 20 valid corpus files through 6 combinations: default, `-c`, `-p`, a file argument,
   `-` + stdin, and `-c FILE`;
3. Runs each of the 22 invalid corpus files through 3: default, `-c`, and a file argument;
4. 13 paths × 2 output modes, 9 invalid paths, 12 CLI boundaries, 4 256 KiB boundaries, and
   the default/compact output of a 141 KiB document;
5. Uses `cmp` on stdout/stderr and compares exit codes; on a difference it prints the first 40 diff lines.

Result:

```
zjq compare: 259 cases, 259 passed, 0 failed
```

Additional verification:

```sh
python3 probes/fuzz_diff.py /tmp/zjq /tmp/zjq_ref 1000 21
# fuzz ok: 1000 docs, 3000 runs each side
python3 probes/oracle_check.py /tmp/zjq
# oracle: 40 checks passed, 0 failed
```

`--opt` also ran the full 259 cases and 3,000 fuzz iterations, with behavior identical to the C build.

### 1.4 Deliverables

| path | description |
|---|---|
| `zjq.zcr` | zincar implementation |
| `ref.c` | single-file C99 reference implementation |
| `corpus/valid/*.json` | 20 valid corpus files |
| `corpus/invalid/*.json` | 22 invalid / out-of-subset corpus files |
| `run_compare.zcr` | compiles both sides + byte-for-byte differential comparison on 259 cases |
| `probes/fuzz_diff.py` | random differential fuzz test |
| `probes/oracle_check.py` | independent semantic oracle using Python `json` |
| `probes/*.zcr`, `probes/incbug/` | minimal reproductions for §2/§3 |

## 2. Problems at the language level

Each item below gives a minimal example and this project's way around it. They are not all "bugs" —
many are things the spec says outright are "not done" — but they are what writing a real program actually costs.

### 2.1 No global variables / module-level state

```c
var g = 0;
fn main() i64 { g = 1; return g; }
```

Actual diagnostic:

```
globalvar.zcr:1:1: syntax error: only struct / fn / unsafe fn and const are allowed at the top level, found "var"
```

**Workaround**: all state is passed explicitly. In `zjq`, `Parser` (src/pos/arena/used/err_*)
and `Writer` (buf/n/pretty) are both `*T`, threaded from `main` into every parse/emit function.
It reads like manually passing `self`, and function signatures routinely carry one extra argument.

### 2.2 `alloc` size must be a compile-time constant, and lifetime is the function frame

```c
fn main() i64 {
    let n = 10;
    let p: *u8 = alloc(n);
    return 0;
}
```

Actual diagnostic:

```
dynalloc.zcr:3: semantic error: the size of alloc must be an integer literal or constant (the stack frame is fixed when the function is entered)
```

This has two direct consequences:

- You cannot allocate by input length. `zjq` can only fix three constants up front, `SRC_ALLOC = 262145`,
  `ARENA_CAP = 8388608` and `OUT_CAP = 8192`; input over 256 KiB is rejected
  outright. Making the limit a command-line argument does not work either.
- `alloc` in a helper and then returning the pointer makes it dead the moment the function returns (§3.9). So
  `new_node` cannot allocate for itself and must carve out of the `Parser.arena` handed in by the caller.

**Workaround**: one owner (`main`) allocates a large arena, and every subfunction only does bump
allocation. Every AST node in `zjq` is carved from `parser.arena`, and the node holds only offsets/
pointers, never "memory it allocated itself".

### 2.3 No dynamic arrays / Map / sorting / hashing

Array lengths are fixed and `alloc` cannot grow; there is no `Vec` and no Map. A JSON AST would most
naturally be `readonly Node[]` + `map[string]Node`, and in zincar it can only be:

- nodes chained through `next: *Node`;
- array indexing by subscript is O(n), and object indexing by key is O(n) too (`obj_get` compares keys in order);
- the container size limit is set by the arena byte count, not by logical capacity.

A query into `.items[1999]` on a large document walks 1999 nodes each time; a 141 KiB document is still
fast enough (see §4), but that is "the input is small" hiding it, not a suitable data structure.

### 2.4 `include` is textual expansion, with no modules / namespaces

There is no `use`, no modules, and no privacy. Every `fn`/`const`/`struct` shares one global
namespace. When two files both define `helper`:

```
dupfn/b.zcr:1: semantic error: function helper is defined more than once
```

**Workaround**: prefix every internal name. `rt/` uses `zcr_`, and `zjq` uses `w_`, `obj_get`,
`arr_get`. This is not a style question; it is the only way to avoid name collisions. Also, include has no
`-I` search path, so paths can only be strings relative to the source file (which is exactly where §3.1 bites).

### 2.5 No `null` / Option / Result, and `0` is the pointer sentinel

The spec is explicit that there is no `null` literal and a null pointer is `0`. But JSON itself has `null`, so
"the lookup failed" and "the value found is null" must be distinguished. One `*Node` return value is not enough.

**Workaround**: `walk_path` returns a three-state `i64` (1 success / 0 not found / -1 path syntax error),
the result is written back through a `**Node` out-parameter, and the node uses `tag` to distinguish `T_NULL`. A parse
error is likewise two fields, `Parser.err_kind + err_pos`, rather than a `Result`.

```c
// wanted: fn get(n: *Node, path: *u8) ?*Node
// actual:
fn walk_path(root: *Node, path: *u8, out: **Node) i64 { ... }
```

### 2.6 Strings are NUL-terminated addresses, and the length must be carried separately

```c
let s = "a\0b";
// zcr_strlen(s) == 1, not 3
```

JSON strings may contain `\u0000`, so every string in `zjq` is `readonly u8[]`
(ptr + len) rather than a bare `*u8`. `zcr_strlen`/`zcr_strcmp` are used only for command-line arguments and
static literals; keys/values in JSON text always use slice + `zcr_strncmp`.

### 2.7 No union / enum / struct literals, and uninitialized fields are undefined

AST nodes have exactly one struct:

```c
struct Node { tag: i64, text: readonly u8[], val: *Node, next: *Node }
```

`text` is a source-text slice for numbers, a decoded arena slice for strings, and the key for object members;
`val` is the first element for arrays, the first member for objects, and the value for members. **The compiler
does not check these reuses**, and getting it wrong means using a pointer as a length.

Memory from `alloc` is undefined and the language has no struct literals, so every field has to be assigned
manually. Initializing all four fields without omission in `new_node` is part of correctness.

### 2.8 `main`'s argv is a hidden ABI the spec has not caught up with

`spec/v0.md §3.8` still says "main in v0.2 still cannot get argv", but `rt/zcr.zcr`
already provides `zcr_argc(sp)` / `zcr_argv(sp, i)`, and the compiler's own programs all write
`fn main(h, sp)`. The real rule is:

- `main`'s first parameter is the 64 KiB heap address mmap'd by `_start`;
- the second parameter is the entry stack pointer, and argv must be read through it;
- when you only write `fn main(sp)`, `sp` receives the heap address.

`probes/argvtrap.zcr` writes `fn main(sp)`; running it:

```
$ /tmp/argvtrap one two three
argc(as seen)=0
```

It does not crash but quietly reads the wrong object — because the heap is a zero page. **Workaround**: copy
the compiler's own `fn main(h, sp)`; `h` must stay as a placeholder even when unused. This is not a language
error but a fork between the spec and the implementation, and anyone writing a CLI trips over it once.

### 2.9 Only five syscalls, and no way to create or write files

`sys_open` has no `O_CREAT`, no third mode argument, and there is no `unlink`/`mkdir`/
`rename`/`getcwd`. `zjq` only writes to stdout, so it is unaffected; but a "real CLI"
that wants to write results back to a file can only do so through shell redirection. The `$RT` of `include`
also depends on the cwd, because the language layer cannot get `__file__`/`getcwd` (one root of §3.1).

### 2.10 Assorted friction

- `alloc` deliberately does not infer types: `let p = alloc(16); p[0] = 1;` reports
  `p is not a pointer or array, cannot use [i] (write a type annotation first, e.g. buf: *u8)`. You must write
  `let p: *u8 = alloc(16);`. This is a safety consideration, but it costs an annotation at every alloc site.
- Semantic errors carry only a line number, no column (the AST does not store columns); lexical/syntax errors
  have a column. To locate a type problem in a large expression you can only look at the whole line.
- `let` is immutable by default, and reassignment is a compile error. Good in itself, but people used to C
  forget `var` for `child`/`pair` in `w_node`'s loop (I did once).
- There is no `+=`/`++`, so every increment is written `i = i + 1`; code in long loops visibly gets longer.

## 3. Compiler / toolchain bugs

### 3.1 BUG: include's relative-path resolution depends on cwd and how the source path is assembled

**Severity**: high. For the same source file, changing the directory or the path spelling can make include
resolve to a different file, fail, or succeed silently. The promise in spec §3.12 is that "paths are relative to
the directory of the file that includes them", and that is not what happens. `$ROOT` below is the repo root.

#### Reproduction A: using a bare filename in the file's own directory breaks `..`

The files:

```c
// probes/incbug/lib.zcr
fn helper() i64 { return 7; }
```

```c
// probes/incbug/sub/main.zcr
include "../lib.zcr";
fn main() i64 { return helper(); }
```

Commands and expectations:

```sh
# compile from the parent directory: should succeed per the spec, and it does
cd experiments/real-project/probes/incbug
$ROOT/bin/zincar sub/main.zcr -o /tmp/incbug1 && /tmp/incbug1
# expected/actual: exits 7

# enter the directory holding the file and use a bare filename: same source, still should succeed per the spec
cd sub
$ROOT/bin/zincar main.zcr -o /tmp/incbug2
# expected: compiles successfully
# actual:
# lib.zcr:1: error: cannot read file
# exit code 1
```

The root cause is `ld_norm` in `compiler/loader.zcr` (around line 131): the base is **the dirname of
the source file path string**. With `main.zcr` the base length is 0, so `ld_norm`'s segment stack starts
empty; on `..` it pops only when `sp > 0`, otherwise it ignores it outright (clamped at the base root). So
`../lib.zcr` is rewritten to `lib.zcr` and then resolved against the **cwd** — which is
`sub/`, so the file is not found. Per the spec, `..` should climb one level out of the file's own directory.

#### Reproduction B: a surplus `..` is not reported and is silently clamped to the cwd base

```c
// probes/incbug/sub/over.zcr
include "../../../../../../lib/io.zcr";
fn main() i64 { zcr_println("over-run include compiled"); return 0; }
```

```sh
cd $ROOT
$ROOT/bin/zincar experiments/real-project/probes/incbug/sub/over.zcr -o /tmp/over
# expected: the path runs past the repo root, so "cannot read file"
# actual: compiles successfully
/tmp/over
# over-run include compiled

cd /tmp
$ROOT/bin/zincar $ROOT/experiments/real-project/probes/incbug/sub/over.zcr -o /tmp/over2
# actual:
# /.../670b6a/lib/io.zcr:1: error: cannot read file
```

The same source compiles from the repo root with a relative path, but not from `/tmp` with an absolute path. The
reason is the same: the relative base has only 5 segments, so the extra one of the 6 `..` is clamped away and the
remaining `lib/io.zcr` is resolved against the cwd (the repo root), where it happens to land; the absolute path
is not clamped at the repo root and really climbs to `670b6a/`, so it fails.

#### Impact and temporary workarounds

- Build commands must run from the repo root, using a directory-bearing path such as
  `experiments/real-project/zjq.zcr`; bare filenames and drifting cwds are not allowed.
- `run_compare.zcr` therefore `cd "$ROOT"` in a subshell before compiling, and documents it in the README.
  The user's first instinct (enter the directory and run `../../bin/zincar zjq.zcr`) fails.
- The diagnostic only prints the rewritten `lib.zcr:1`, with no sign that `../` was dropped, so debugging is expensive.
- Desired behavior: include resolution should depend only on the real directory of "the file that includes it";
  a path past the root should resolve against the real parent directory or fail explicitly, never be silently
  clamped and reinterpreted against the cwd. Spec §3.12 has no "clamp" clause, and the loader's comment admits
  this is a difference from Python `Path.resolve()` — but a difference must not change the portability of one source.

### 3.2 Documentation bug: the argv ABI was never written into the spec

Not a code-generation error, but it directly trips anyone writing a CLI: `spec/v0.md §3.8` says main
cannot get argv, while `rt/zcr.zcr` actually provides `zcr_argc`/`zcr_argv`, and the compiler source uses
`fn main(h, sp)`. The minimal reproduction is §2.8 (`probes/argvtrap.zcr`, `fn main(sp)`
prints `argc(as seen)=0`).

Desired: the spec should state `main`'s parameter convention (the first is the heap, the second the entry sp),
or provide an explicit entry such as a documented argv view, instead of leaving users to guess by reading compiler source.

### 3.3 Bugs that were not found (recorded explicitly)

- The default backend and the `--opt` backend behave identically across 259 cases and 13,800 fuzz inputs;
  no miscomputed values, out-of-bounds accesses, wrong offsets, or exit-code forks were found.
- `--safe` was not used for this project: `zjq` is a raw program (alloc/get8/put8/struct pointers) and
  is not in the safe subset. That is not a bug, it is scope.

## 4. Performance / memory observations

Environment: Apple Silicon (arm64 macOS), the C build with `cc -O2`, the zincar build on the default
(no `--opt`) path. The numbers are rough measurements; process startup dominates small inputs.

### 4.1 Build

| item | zincar | C |
|---|---|---|
| cold build (`.build` removed) | 2.60 s | 0.22 s (including headers) |
| warm build (`.build` already present) | 0.08 s | 0.22 s |
| artifact size | 49,428 B | 34,344 B |

Of the 2.6 s for a zincar cold build, most goes to first getting the frozen compiler running; the real path
that compiles `zjq.zcr` is 0.08 s, faster than C. The artifact is 44% larger, matching "include is textual
expansion + no dead code elimination" (`zjq` uses only a small part of `rt`, yet the whole `io.zcr` went in).

### 4.2 Run (`big.json` at 141,059 B)

| scenario | zincar | C |
|---|---|---|
| `-q .items[1999].name` ×100 | 0.444 s | 0.233 s |
| `-c` full output ×100 | 0.468 s | 0.538 s |
| peak RSS (pretty) | 3.38 MB | 3.92 MB |
| retired instructions (pretty) | 73.9 M | 112.8 M |

zincar is actually slightly faster on compact output (fewer instructions); on the path query C is about 2×
faster, because each `arr_get` in the zincar build walks 1999 nodes along the chain, while C's node layout/allocator
is friendlier to the cache (same algorithm). With `--opt` the same query is about 0.33 s real / 0.12 s
user, so CPU time is roughly on par with C; that also shows §2.3's linked-list container is the next thing to replace.

### 4.3 Input limit (a single string of 262,144 B)

| item | zincar | C |
|---|---|---|
| peak RSS | 2.15 MB | 2.20 MB |
| retired instructions | 84.3 M | 95.0 M |
| 1,000 small-input queries | 1.818 s | 1.910 s |

zincar's 8 MiB arena is reserved on the stack and touched on demand, so RSS does not jump by a full 8 MiB;
this input actually touches only about 2 MB. Small inputs are dominated by fork/exec, so the two builds are negligible apart.

## 5. If we could start over, the three things I would want added to the language first

1. **Modules / namespaces + stable include resolution (including `-I`).**
   Include is currently textual expansion, every name is global; worse, path resolution depends on the cwd and
   how the source file path is assembled (§3.1), so the same project fails when moved to another directory.
   A module-level `var` would also solve §2.1's threading of global state as an argument — the first hurdle for any program with more than one file.

2. **Growable containers + an explicit allocator lifetime.**
   Give `readonly T[]` a `push`/reserved capacity, or an allocator with `alloc/free/reset`, so "allocating to the input
   size" becomes possible. Today we can only use a fixed arena + linked list, and `alloc` cannot take a
   runtime length; ASTs, the string pool, and the output buffer all have to be capped up front.

3. **Typed sum types / Option / Result / null.**
   JSON null, a missing path, and a parse failure are currently told apart only by the `0` sentinel, the `tag` field,
   and an out-parameter (§2.5, §2.7). With `?T`/`Result` and real enum/union, `walk_path` could return `?*Node`, and
   the AST would not need one `text` field carrying three meanings.

If only one more could be added: write `main`'s argv entry into the spec and give it an ordinary function signature
(§2.8/§3.2), otherwise every CLI has to guess the ABI once.
