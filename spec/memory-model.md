# Memory model ADR — from "raw i64" to "checked"

> Historical decision record. For current fixed array ownership, read-only/writable
> views and return provenance, see [the language specification](v0.md#318-array-views-t-and-mut-t).
> This record describes the older aliasing model, not current array assignment rules.
> For the current checked-mode guarantees and limits, see [memory-safety.md](memory-safety.md).

> Status at the time of this record: **checked pointers/arrays and slice values are implemented** (2026-12: `[N]T`/`readonly T[]` index and range
> checks, slices, `ptr`, slice fields, slice returns); **the unsafe boundary is implemented** (`--safe` +
> `unsafe fn` / `unsafe { ... }`). A safe function's arguments cannot be `*T` / `[N]T`;
> the region/arena library prototype is in `lib/region.zcr`, `lib/vec.zcr`, `spec/safe-alloc.md`.
> Local `[N]T` initializers now reserve frame storage under `--safe`. Assignment still aliases;
> this is not a value-semantics array.
> Landing: `spec/v0.md §3.9` / `§3.15`.
> Evidence programs: `experiments/json.zcr` (raw) and `experiments/json_safe.zcr` (explicit checks).
> This page only answers "should we do it, which tier first, what has to change" — no vision.

## 1. What the current model actually guarantees (almost nothing)

- At runtime there is only `i64`: addresses, characters and return values are all integers, with no type to check.
- `alloc` is valid **inside the function frame** and dies when the function returns; the contents are **uninitialized** (`spec/v0.md §3.9`).
  The same `alloc` at the same site reuses the same address within one call, so a loop does not eat more and more.
- On `[N]T`, `p[i]` gets `i < 0 || i >= N → trap` inserted by the compiler (stderr diagnostic + exit 1);
  `*T` still just computes `p + i * width`, **unchecked** (explicit unsafe region).
- A pointer can be conjured from an integer (`let p: *Node = st.bp`), with no conversion check at all.
- `0` serves as null and `-1` (written `0 - 1`) as an error sentinel; both are plain i64.

Conclusion: out-of-bounds, dangling, null dereference, uninitialized read, type confusion/aliasing for `*T` are **all still "legal"**;
out-of-bounds indexing on `[N]T` has gone from UB to a defined failure. The compiler stops nowhere else; when it breaks, it is just "the numbers are wrong".

## 2. Five concrete threats (each has a source in the repository)

| Threat | Repository evidence | Consequence |
|---|---|---|
| **Out-of-bounds read/write** | `experiments/json.zcr:154`'s `st.buf[i]` has no local range check on entry to the function and relies on the caller; `:77` only checks `pos >= n`, not `pos < 0`; these are `*T`/hand-passed lengths, and `spec/v0.md §3.15` still says `*T` is unchecked; the comment at `examples/wc.zcr:55-56` admits it itself ("no upper bound check, `count_lines` reads past the allocated region"); `rt/zcr.zcr:10-15`'s `zcr_strlen` ends by finding a 0, with no length | reads/writes through adjacent stack variables or bytes past the arena, silently corrupting other data (`[N]T` indexing is checked; these are all `*T`) |
| **Dangling pointer** | `spec/v0.md §3.9`: alloc dies with the function return. `experiments/json.zcr:372` must put the arena in `main`'s frame so that `new_node` (`:93-104`) can `return` nodes to `parse_*`; if the arena were `alloc`'d in `new_node`'s own frame, the returned `*Node` would dangle immediately. `compiler/ir.zcr:118-128` uses a caller-held `h` + `halloc` instead of `alloc`, precisely to survive across frames | reading/writing with an old frame address, corrupting the stack of later frames; no check or diagnostic |
| **Null pointer use** | `experiments/json.zcr:102` `p.c = 0` / `:208 if (last == 0)` / `:316 while (ch != 0)` all rely on hand-written null checks; `:329 let v = k.c; stat(v,…)` is safe only because of the **unwritten** invariant that "object keys always have a value". `0` is null and `0 - 1` is an error sentinel, but writing `node.c.tag` after `node.c = 0` is a dereference of address 0 | SIGSEGV, or reading memory near address 0 |
| **Uninitialized alloc** | both `spec/v0.md §3.9` and `ir/README.md:124` say "contents uninitialized"; `ir/interp.py:273-284`'s `alloca` only moves sp, it does not clear; so `experiments/json.zcr:382-389` sets `stats.* = 0` field by field, and `experiments/json_v0.zcr:366` needs `zcr_memset(acc, 0, ACC_BYTES)` | reads an arbitrary i64 (possibly an address/length left by another stack frame); using it as a pointer breaks |
| **Aliasing / type confusion** | in `experiments/json.zcr`, `node.a` under different tags is at once an integer (`:179`), a string start (`:137`), and a child/key pointer (`:209`/`:261`); `node.b` is at once the string length (`:138`) and the array/object count (`:214`/`:267`). `st.bp` is an i64, yet is reinterpreted as `*Node` (`:94`) — the same arena has two aliases, an "integer cursor" and a "node pointer" | writing with the wrong interpretation silently corrupts the tree; the compiler does not distinguish `i64` from `*Node` |

## 3. The bootstrap constraint → there must be an explicit `unsafe` / raw boundary

The compiler itself (`compiler/`) and `rt/` are built on raw memory: `compiler/ir.zcr`'s `halloc` reads
the `h + 112` watermark, `get64(h + 120)`; `compiler/backend.zcr` uses a fixed-offset operand table;
capacity is derived from `limits.zcr`. **You cannot make the compiler checked first and then talk about safety** —
that needs a compiler that can compile checked syntax first, a chicken-and-egg problem. Per the syntax ladder in
`seed/README.md`: implement the new syntax in `compiler/` with the old syntax → bootstrap one generation → rewrite it with the new syntax.

So the goal is not "everything checked", but **user code safe and the raw boundary explicit**:

- **safe region**: ordinary user programs in `examples/`, `experiments/`. Out-of-bounds/null/uninitialized
  are checked by the compiler-inserted checks (see section 4 (a)).
- **unsafe region**: the raw block from `alloc`, the `i64 → *T` reinterpretation, pointer arithmetic, arena bump,
  and `rt/` and `compiler/` as a whole. Marked with `unsafe { … }` / `unsafe fn`, **greppable**,
  and review looks only at these lines (landed in 2026-12: `--safe` + the `unsafe` syntax, see
  `spec/v0.md §3.21` and `tests/safe.sh`).
- The boundary should be explainable in one sentence: **"safe code cannot contain `alloc`, the `*T`/integer
  conversions, or raw pointer arithmetic; those three appear only in unsafe."** `json_safe.zcr` has already collapsed these three kinds into
  10 sites (section 6), showing the boundary is controllable in size.

This matches Rust's trade-off: unsafe is not a taboo, but a **bounded, auditable** block.
The compiler itself is that bounded block, and is actually easier to review.

## 4. Four tiers and their cost

| Tier | What it buys | Cost (spec / IR / backend) | Verdict |
|---|---|---|---|
| **(a) C-like but checked** | keep `*T` + i64; give pointers a runtime length, check `0 <= i < len` on `p[i]`; check null before dereference; `alloc` results carry a length; statically reject "returning a pointer to this frame" | spec: `§3.9` defines the alloc length and escape, `§3.15` defines out-of-bounds as a **diagnostic** rather than UB. IR: **zero changes for checked pointers** — the frontend lowers `p[i]` to `if (i<len) load else trap`. | **Done**: `[N]T`/`readonly T[]` index and range checks; `--safe` puts raw operations (`*T`, alloc, ptr) inside the unsafe boundary, so safe code no longer produces null/frame escape |
| **(b) slices (ptr+len)** | `alloc` returns a slice; indexing is a built-in check; raw pointers only in unsafe; the length travels with the value, killing hand-passed `wl`/`st.n` | a slice is a two-word value → the IR must express `(ptr,len)`, the backend must pass it in two registers/stack slots; struct fields may need slices; the internal ABI changes (the C ABI waist does not) | **Done**: `readonly T[]`, ranges, `ptr`, slice fields, slice returns (sret) |
| **(c) ownership / borrowing** | compile-time proof of no dangling, no aliasing | needs a full type system + lifetimes + mutability checks, i.e. a different language; spec/IR/backend all rewritten | not in v0 |
| **(d) GC / RC** | no manual lifetimes | **Rejected**: freestanding has only 5 syscalls, no libc, requires determinism; GC would need new syscalls and nondeterministic pauses | not doing |

**Recommendation: (a) first, then (b).** The reason is not "it looks stable", but two verifiable facts:

1. (a) can land in the **language of today** — `json_safe.zcr` writes the boundary as explicit checks via `st.n` / `abase` / `aend`
   and the behavior is completely unchanged (section 6).
2. (b) is the natural next step, because the compiler **already hand-passes `(ptr,len)`**: `zcr_write_n(fd,p,n)`,
   `json_safe.byte_at(st,i)`, `st.buf/st.n`. A slice is just that convention frozen into a value.

What has to change, in order:

- **spec**: `§3.9` spells out that alloc results carry a length and that out-of-bounds/null dereference is a **defined failure** (exit
  code + diagnostic, not SIGSEGV); `§3.15` writes the `p[i]` check into the semantics; add the `unsafe` and null
  spellings/semantics; define the frame-escape rule (statically reject returning a pointer to this frame, or a runtime canary).
- **IR**: checked pointers add no instruction, the frontend lowers the checks to the existing `br` / comparison / `syscall exit`;
  slices add slice values (two temporaries) and the length-carrying `chk_load` / `chk_store`.
- **backend**: checked pointers only need the failure block (`sys_exit(1)` + diagnostic, existing capability); slices add
  `(ptr,len)` two-register/two-slot passing and a few new encodings.
- **The frozen Python side does not move**: the syntax ladder runs only in `compiler/`, matching the 2026-12 freeze.

## 5. Explicitly not done

- No GC/RC (see (d)).
- **Not** making the compiler safe first (chicken and egg).
- No proving safety by comments or "I remember it was checked here" — a check must **fail to compile** when it is
  missed, or report a diagnostic at runtime.

## 6. Evaluation: `experiments/json_safe.zcr` shows (a) is feasible in the current language

**unsafe sites = 10** (one more is the explanatory text in the file header, not counted). All are the two boundary kinds
described in section 3:

1. raw alloc ×4: `buf`, `arena`, `st`, `stats` (the length is just a compile-time constant next to them).
2. arena address as i64 ×3: `st.bp = arena`, `st.aend = arena + ARENA_CAP`, `st.abase = arena`.
3. `i64 → *Node` ×1: `new_node`'s `let p: *Node = st.bp`.
4. bump pointer arithmetic ×1: `st.bp = st.bp + NODE`.
5. raw pointer arithmetic ×1: `read_stdin`'s `sys_read(0, buf + total, cap - total)`.

**The checked parts (none of them inside unsafe):**

- Every input byte read goes through `byte_at(st,i)`: `i < 0 || i >= st.n` returns `-1`, which does not clash
  with a real byte (0..255);
- Every node cut from the arena checks the lower bound `bp >= abase`, overflow `bp+NODE < bp`, and upper bound
  `bp+NODE <= aend`;
- null is checked before every node dereference (`stat`'s `node`, the object key's value `v`, and `ch`/`k`'s `!= 0`);
- `stat` changed from void to returning i64, and failure bubbles up to `main` and exits with 1.

**Verification result** (`--target=macos-aarch64`, compiled/assembled/run with `.build/bootstrap/macos-aarch64/zincar1` +
`zincar-as`):**

| Sample | Output (the two byte-identical) | Exit code |
|---|---|---|
| `json_samples/nested.json` | `objects=7 arrays=4 strings=20 ints=7 true=2 false=1 null=1 depth=5 sum=69` | 0 |
| `json_samples/flat.json` | `objects=0 arrays=1 strings=0 ints=10 true=0 false=0 null=0 depth=1 sum=55` | 0 |
| `json_samples/escapes.json` | `objects=1 arrays=0 strings=13 ints=3 true=0 false=0 null=0 depth=1 sum=-987654363` | 0 |
| `json_samples/deep.json` | `objects=4 arrays=11 strings=4 ints=5 true=1 false=1 depth=6 sum=-9` | 0 |

- **Byte-identical** to `experiments/json.zcr` on 4 samples; also independently recomputed with Python `json`
  the same counts (keys counted as strings too, root depth = 1), and all 4 samples agree — showing "both
  sides wrong together" is not the risk here.
- Illegal input (unclosed string/object, trailing garbage, `1.5`, bad literal `tru`, missing value, empty input)
  both programs **exit non-zero** (both 1).
- `./bin/zincar run tools/archcheck.zcr --raw -- layers.toml $(find cc ir limits asm0 tests -name '*.py')` and `./bin/zincar run tools/capcheck.zcr --raw -- compiler/*.zcr` both pass (no change to `compiler/`).

**Conclusion: for this program, (a) is feasible, with no blocker.** The information the boundary needs (`st.n`,
`abase`/`aend`, the null sentinel) is available today.

**Honest gaps (not faked as solved):**

1. The length is a **hand-passed convention**, not bound to the pointer. `byte_at`'s trust comes from the single fact
   "`st.n <= BUF_CAP`", established in `main` and never changed afterward; `match_word`'s `w[k]` trusts that the caller's
  `wl` equals the literal's real length. **The index check on `[N]T` has already been added by the frontend**, but `*T` has no
  length at all, and hand-passed lengths like `byte_at`/`w[k]` are still "**checked by the code**" — miss one site and it still compiles.
  This is exactly why (b)'s slices bind the length to the pointer.
2. Frame escape is **completely unchecked**. `json_safe` just follows the "put the arena in `main`" convention; if you
  move the arena into `new_node`, it still compiles and still returns a dangling pointer.
3. `alloc` sizes are still compile-time constants, so "runtime length" covers only **indexing**, not the dynamic n of
  `alloc(n)`.

**Checked pointer and array indexing implemented (2026-12):** codegen lowers `p[i]` /
`p[i] = v` on `[N]T` (static N known) automatically to `if (i < 0 || i >= N) trap` — writing
`<file>:<line>: index out of bounds` to stderr and exiting with 1, adding no IR instruction (comparison + `br` + failure block).
The index expression is evaluated once; `*T` explicitly gets no check inserted. The regression net is `tests/front.sh [3b2]`
(out-of-bounds read/write, negative index, in-bounds, `*T` no trap), plus the 4 samples and 7 kinds of illegal input in section 6 of this file.
**Gap 1 is closed for `[N]T` and still open for `*T`/hand-passed lengths.**

**Advanced in 2026-12:** slices/ranges/`ptr`/slice fields/slice returns are implemented; `--safe` has implemented the
unsafe boundary (`tests/safe.sh`); `json_safe.zcr` has switched to `readonly u8[]` and slice fields.
**Advanced in 2026-12:** a safe function cannot have `*T` / `[N]T` parameters (the call site can no longer disguise an
integer as a pointer); the region/arena library prototype (`lib/region.zcr`, `lib/vec.zcr`)
lets safe code cut blocks by runtime length, with the backing `alloc` appearing only once in the caller's frame.
A fixed local buffer no longer needs raw allocation: `let buf: [1024]u8 = [];` reserves
and clears frame memory, and `let a: [2]i16 = [-1, 42];` initializes both slots directly.
A second binding aliases the first; slice views do not extend its lifetime.
The frame escape check follows these bindings just as it follows `alloc`. See
`examples/io.zcr` for a safe input buffer and `tests/safe.zcr` for alias/escape cases.

**Next step:** a typed region / value-semantics array; lifetimes and reset generation still rely on convention.

---

### Reproduction commands

```sh
PY=python3.12 ./tools/bootstrap.py
B=.build/bootstrap/macos-aarch64
$B/zincar1 experiments/json.zcr      --target=macos-aarch64 > /tmp/ref.s
$B/zincar-as /tmp/ref.s --target=macos-aarch64 > /tmp/ref && chmod +x /tmp/ref
$B/zincar1 experiments/json_safe.zcr --target=macos-aarch64 > /tmp/safe.s
$B/zincar-as /tmp/safe.s --target=macos-aarch64 > /tmp/safe && chmod +x /tmp/safe
for f in experiments/json_samples/*.json; do
  /tmp/ref  < "$f" > /tmp/a; /tmp/safe < "$f" > /tmp/b; cmp /tmp/a /tmp/b || echo "DIFF $f"
done
```
