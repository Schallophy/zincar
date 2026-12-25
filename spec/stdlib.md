# zincar standard library (v0)

This file defines what belongs in the standard library, who pays for it, and
how public APIs expose that cost.

## API design: convenient defaults, explicit control

Make ordinary operations straightforward and safe. Where applications have a
real reason to choose how an operation uses resources or handles failures,
also provide an entry point that lets the caller make that choice. This is
not a requirement to provide two versions of every API.

- A convenience API may manage buffers and choose reasonable defaults. Its
  contract must say whether it allocates or copies, who owns any retained
  storage, and how allocation or limit failures are reported.
- A control-oriented API should let the caller supply buffers, capacity bounds
  or a streaming destination where those decisions matter. An allocation-free
  or zero-copy promise applies only when documented for that entry point.
- Keep validation and format semantics shared. A resource-policy choice must
  not silently truncate, skip data, turn a partial result into success, or
  relax safety checks. Avoid requiring callers to honor a lifetime that the
  API cannot enforce.
- Keep optional convenience machinery out of the low-level path. This policy
  does not change the caller-owned storage contract of the data abstractions
  in §9.

## Naming

Public standard-library names should be short, unambiguous, and readable at
call sites:

- Functions use lowercase `snake_case`, concrete English words, and symmetric
  families. Common conventional abbreviations are allowed, including unit
  suffixes `ns`, `us`, `ms`, `s`; `len`, `pos`, `iter`, `eq`, `fd`, `min`/`max`;
  and established type tokens and acronyms (`i8`, `i16`, `i32`, `i64`, `u8`,
  `u16`, `u32`, `u64`, `f32`, `f64`, `str`, `UTF8`, `JSON`, `RFC3339`, `TCP`,
  `IO`).
- Keep `_len` as the canonical length suffix (matching builtin `len`); use
  `bytes` versus `text` consistently, and `_line` where a name denotes an
  appended line feed.
- Constants use `UPPER_SNAKE_CASE` with full words; reject cryptic one-letter
  prefixes or suffixes such as `T_`, `E_`, `W_`, `VF_`, or `_z` (for example
  JSON uses `TYPE_ERROR`, `ERROR_ARG`, and `WRITER_ERROR_INVALID`).
- `std.io` and `std.time` keep their established concise names (`print`,
  `println`, `eprint`, `eprintln`, `read`, `write_all`, `write_text`,
  `write_line`; `monotonic_ns`, `duration_ns`, `duration_us`, `duration_ms`,
  `now`).

---

## 1. The cost model: the standard library bears interest in a bootstrap language

C's standard library is shared: `printf` lives in libc, a hundred programs link it, and only one copy is stored on disk.
zincar has no such thing — **`include` is textual expansion**, equivalent to full static linking, and with no
dead code elimination and no conditional compilation.

Measured (`tests/stdlib.sh` re-measures it):

| Measure | Value |
|---|---|
| A program with only `return 0`, after including rt | **262 lines of IR, 20 functions** |
| Delete 8 lines from rt (two printlns) | the product loses **18 lines of IR** |
| Conversion | **1 line of zincar source ≈ 2.25 lines of IR** |
| In the product of `hello.zcr` (20 lines), the share of rt | **over 90%** |

Conclusion: **every line the standard library adds, every program that includes it pays for in full.** Small programs pay the
most — the few lines they really use are buried in the hundreds they do not.

This is not a defect, it is the price of freestanding (see the four hard constraints in the README). Since it cannot be avoided,
do the accounting clearly, then draw the line by the numbers.

---

## 2. Two directories, one rule

| Directory | What it is | Admission bar |
|---|---|---|
| `rt/` | the compiler runtime | the compiler itself **has a call site** (or is called by another function inside rt) |
| `lib/` | the user standard library | the compiler **uses none of it** |

The rule is only one, but it has two directions; missing either one makes it fail:

- A function nobody uses is not allowed to linger in `rt` — otherwise the compiler carries it for nothing.
- The compiler is not allowed to depend on `lib` — otherwise the layering is reversed, and a change to lib hangs the compiler.

Both are checked automatically in section 2 of `tests/stdlib.zcr`: count the call sites in `compiler/*.zcr`;
if there are none it reports "it belongs in lib"; conversely it checks whether any function in `lib/*.zcr` is called by the compiler.
`tests/data.zcr` exercises the data abstractions themselves.

**"Short, so put it in rt" is wrong.** The criterion is who uses it, not how short the code is.
`zcr_println` is only four lines, but the compiler never outputs "a line ending in a newline" (it outputs a product,
and the newline is decided by the product format), so it is in `lib`.

Conversely, `lib/io.zcr` currently has only **one function**; that is not being lazy, it is the admission bar doing its job:
right now only that one function satisfies both "users want it" and "the compiler does not".

---

## 3. Output: four layers, each doing one thing

```
Layer 0   sys_write(fd, p, n)       the syscall itself, doing nothing
Layer 1   zcr_write_n(fd, p, n)     range + short-write handling (loop until written)
Layer 2   zcr_print / zcr_putn / zcr_putc     value → byte, no format string
Layer 3   consecutive calls          concatenation
```

The key of layer 2 is **taking values, not format strings**. So each function's implementation length is countable:

| Function | What it does | Size |
|---|---|---|
| `zcr_print(s)` | NUL-terminated string | 1 line (`strlen` + `zcr_write_n`) |
| `zcr_putn(n)` | decimal i64, full range | 30 lines (including `-2^63`) |
| `zcr_putc(c)` | a single byte | 5 lines |

Forty lines cover 99% of "printing program output".

Layer 3 provides no function. **Concatenation is consecutive calls**:

```c
zcr_print("sum = ");
zcr_putn(a + b);
zcr_println("");
```

With no runtime format strings, there is no room for bugs like "the format string does not match the arguments" —
f-string templates (see §3.29 of the language specification and the `std:io` section below) are checked and lowered
by the compiler to these type-directed primitives, not interpreted at runtime. The same f-string templates can also
append directly to growable `Text` and `owned_bytes` owners with `text_append(owner, f"...")` and
`bytes_append(owner, f"...")`; see §3.29 and the owned-buffer/text specifications.

---

## 4. Why there is no printf

**First, v0 cannot write it.** `printf("%d %d", a, b)` needs variadic arguments, but v0's signature is
fixed-length — the parameter list is written into the function header, and the callee has no args array to walk. This is not
"not implemented for now", it does not exist at the language level. (The **number** of arguments has no limit: from the 7th on it goes on the stack,
and x86-64 SysV supports that anyway. What is missing is "the count is only known at runtime".)

**Second, even if it could be written, it should not be written that way.** printf welds three things into one function:

| What it is doing | Its cost | Where it lands in v0 |
|---|---|---|
| Interpret the format string | walk the string once per call | **compile time, disappears** |
| Walk the variadic arguments | walk the stack at runtime | **disappears** (the signature is the parameter list) |
| Value → byte | a piece of code per specifier | runtime, one function per type |

The first two account for nine-tenths of printf's complexity. In v0 their cost is zero — not optimized away,
the language simply gives them no reason to exist.

A normal-sized printf: format-string parsing ~80 lines, specifier dispatch ~50 lines, width/precision/padding
~80 lines, variadic arguments ~20 lines, floats ~300 lines. And v0 has no floats — **you would pay seven-tenths of the size for a type that does not exist**.


**Third, "formatting" is a policy, not a primitive.** To print a `0x` prefix, write `zcr_print("0x")` yourself;
to pad to a fixed width, compute the digit count yourself. These are application-level decisions; letting the standard library decide for you
moves a policy explosion into every product.

---

## 5. The writer: caller-owned buffer, one flush path

What really turns "light" into "heavy" is not formatting, but the **syscall**. `zcr_putc` is one allocation + one
syscall: printing one character takes half a microsecond. For high-frequency output you have to buffer.

`lib/writer.zcr` implements the contract. The handle is a `u8[]` block with a 24-byte header, followed by the data:

```
w +0    fd
w +8    capacity
w +16   length
w +24   data...
```

```c
wr_init(w, fd);      // 0 on success; capacity is len(w)-WR_HDR, must be >= 1
wr_flush(w);         // write the buffered bytes and reset length; empty flush is a no-op
wr_byte(w, c);
wr_bytes(w, s);      // readonly u8[]
wr_str(w, s);
wr_num(w, n);        // signed i64, including the minimum
wr_len(w); wr_capacity(w); wr_fd(w);
```

The why is the same as `region`/`strbuf`: the caller owns the memory, the public functions are safe, and the
handle is `u8[]` so safe code cannot forge a `*Writer`. There is no zero-capacity/unbuffered mode; a writer with
no room is a programming error. `wr_flush` delegates the short-write loop to `zcr_write_n`; a failed or partial
write is fatal instead of silently dropping output. `wr_bytes` rejects source/destination overlap
with the handle, and header/cursor corruption traps through `wr_ok`.

**Why now:** the second user has appeared (tools/tests that write many small pieces), and the contract was already
fixed. The backend's specialized `bo_*` buffer stays; replacing 40 hot call sites is a separate optimization, not a
prerequisite for the user library.

---

## 6. Short writes: it is written only when it is full

`zcr_write_n` must loop writing until all n bytes are written or an error occurs.

The basis is POSIX: `write` allows short writes. Measured: writing 262144 bytes to an unread pipe, the kernel takes
only 65536 and returns. The compiler's product goes through a pipe exactly (`zincar1 x.zcr | zincaras`), and one short write is
**silent product truncation** — the assembler mostly still assembles, only a few functions are missing.

This is the same reasoning as `zcr_readfile`'s looping reads. The read half was fixed long ago; the write half
has had no one to fix it, because "write" looks more like it always succeeds.

**Rule: all output must go through `zcr_write_n`.** The only place that calls `sys_write` directly is
`zcr_write_n` itself; `wr_flush` in §5 calls it.

---

## 7. Explicitly not done

| Not done | Reason |
|---|---|
| Runtime printf-style formatting (varargs, format specifiers, width/precision) | compile-time f-string templates cover typed scalar/str output to `std.io`; no runtime format parser is needed |
| The string family (trim / split / search) | same as above. And once they enter rt, the compiler pays for their IR forever |
| General dynamic arrays / realloc | `lib/vec` and `lib/map` are fixed-capacity region users; resizing and a generic element type wait for a second user |
| Floating-point formatting | `f64` and `f32` format through the canonical bit-pattern kernels `lib/f64_format.zcr` and `lib/f32_format.zcr`, internal `std.io` providers in f-strings where ordinary source values are supported |
| Environment mutation (`setenv` / `unsetenv`, a global `environ`) | the entry stack is read-only; replacing entries needs an owned copy, which waits for a real user |

---

## 8. Current state

| File | Lines | Content |
|---|---|---|
| `rt/zcr.zcr` | 210 | 17 functions, all with compiler call sites |
| `rt/str.zcr` | 149 | string concat / equality / order / search |
| `lib/io.zcr` | 29 | 1 function (`zcr_println`) + include chain (seed-syntax: hello.zcr includes it) |
| `lib/sliceio.zcr` | 76 | Typed slice I/O, including bounded reads through EOF |
| `lib/readfile.zcr` | 13 | Read-only file wrapper for bounded reads |
| `lib/stat.zcr` | 43 | file metadata over the normalized `sys_stat` record |
| `lib/dir.zcr` | 89 | directory handle over the normalized `sys_getdents` stream |
| `lib/cwd.zcr` | 39 | current directory over the normalized `sys_getcwd` primitive |
| `lib/file.zcr` | 94 | whole-file reads/writes and rename over `sys_create`/`sys_open`/`sys_rename` |
| `lib/atomic_file.zcr` | 101 | checked POSIX whole-file replacement with exclusive sibling staging |
| `lib/region.zcr` | 111 | caller-owned arena; the backing block is allocated in the caller; `region_alloc_zero` |
| `lib/vec.zcr` | 140 | fixed-capacity i64 vector on a region |
| `lib/strbuf.zcr` | 247 | bounded string builder (decimal / hex / bool / length-bearing bytes) |
| `lib/bytes.zcr` | 206 | checked length-carrying byte-view scans, escapes and NUL-terminated copies |
| `lib/f64_format.zcr` | 160 | canonical binary64 bit-pattern decimal formatting |
| `lib/f32_format.zcr` | 164 | canonical binary32 bit-pattern decimal formatting |
| `lib/shortest_decimal.zcr` | 407 | shared exact shortest-decimal big-integer include engine |
| `lib/f64_parse.zcr` | 36 | exact binary64 decimal parsing kernel (bit API) |
| `lib/f32_parse.zcr` | 36 | exact binary32 decimal parsing kernel (bit API) |
| `lib/float_parse.zcr` | 375 | shared exact decimal parser (bounded stack big integers) |
| `lib/float_bigint.zcr` | 316 | shared base-2^32 unsigned big-integer include engine |
| `lib/math.zcr` | 644 | deterministic bit-pattern abs/round/min/max/sqrt/fma |
| `lib/transcend.zcr` | 638 | deterministic sin/cos/exp/log/pow bit APIs |
| `lib/map.zcr` | 272 | string -> i64 open-addressing map |
| `lib/hashmap.zcr` | 345 | i64 -> i64 open-addressing hash table (`std.hashmap`) |
| `lib/regex.zcr` | 1471 | compiled bytecode regex engine (`std.regex`) |
| `lib/path.zcr` | 130 | legacy join / dir / base / ext / absolute checks |
| `lib/path_bytes.zcr` | 111 | checked lexical POSIX/Windows byte paths |
| `lib/env.zcr` | 96 | environment: count / get / has; borrowed and read-only |
| `lib/writer.zcr` | 176 | buffered output into a caller-owned u8[] block |
| `lib/proc.zcr` | 31 | process helpers |
| `lib/process.zcr` | — | [synchronous subprocesses](subprocess.md) (`std.process`, POSIX) |
| `lib/tool.zcr` | 289 | test/tool helpers |

The portable float modules `math`, `transcend`, `f64_parse`, and `f32_parse`
are selectable as `std.math`, `std.transcend`, `std.f64_parse`, and
`std.f32_parse`; their relative include fragments (`float_parse`, `float_bigint`,
`shortest_decimal`) are not public `std.*` modules. `hashmap.zcr` and
`regex.zcr` are selectable as `std.hashmap` and `std.regex`.

The 17 in `rt`: `zcr_strlen` `zcr_write_n` `zcr_print` `zcr_eprint` `zcr_eprintln`
`zcr_putn_fd` `zcr_putn` `zcr_eputn` `zcr_putc` `zcr_strncmp` `zcr_memcpy`
`zcr_memset` `zcr_strcmp` `zcr_readfile` `zcr_exit` `zcr_argc` `zcr_argv`.

Before adding anything, ask two questions, and the order cannot be swapped:

1. **Does the compiler itself need it?** Yes → `rt`.
2. **Not needed, but users want it?** → `lib`, and it must be a separate file, included on demand.

If both answers are "no", do not write it.

---

## 9. Data abstractions (`lib`)

The first data layer follows one ownership rule: **the backing memory is allocated by the caller**;
the library only carves bounded blocks out of a `region`. A `region` is itself a `u8[]` with a
32-byte header (used / capacity). This is not a convenience limit; in v0 `alloc` belongs to the
function frame, so a library cannot allocate a block and return it safely.

Handles are `u8[]`, never raw pointers, so safe code cannot forge them by passing an integer.
The library's raw header access is inside `unsafe`; the public functions are ordinary safe
functions. Capacity is fixed at construction; overflow traps or returns a status (see each API).
There is no hidden allocation, no realloc, and no destruction: the region owner decides when the
whole block is reclaimed.

| File | API | Notes |
|---|---|---|
| `lib/vec.zcr` | `vec_new`, `vec_push`, `vec_get`, `vec_set`, `vec_pop`, `vec_last`, `vec_clear`, `vec_len`, `vec_capacity` | element type is `i64`; header + `cap*8` bytes |
| `lib/strbuf.zcr` | `strbuf_new`, `strbuf_init`, `strbuf_append`, `strbuf_append_bytes`, `strbuf_putc`, `strbuf_put_i64`, `strbuf_put_hex`, `strbuf_put_bool`, `strbuf_finish`, `strbuf_len`, `strbuf_capacity`, `strbuf_reset`, `strbuf_truncate` | capacity includes the terminating NUL; `strbuf_append_bytes` copies a `readonly u8[]` including embedded NUL; overflow traps |
| `lib/map.zcr` | `map_new`, `map_put`, `map_get`, `map_has`, `map_del`, `map_len`, `map_capacity`, `map_clear`, `map_slot_used`, `map_key_at`, `map_val_at`, `map_next` | key is a borrowed `str`; value is `i64`; empty key allowed, null key rejected; open addressing + tombstones; no resize |
| `lib/path.zcr` | `path_is_abs`, `path_base`, `path_ext`, `path_dir`, `path_join` | pure string operations; functions that produce a new string write into a caller `u8[]` |

Example (the public functions are callable from `--safe` code; only the backing `alloc` is unsafe):

```c
var r: u8[] = 0;
unsafe { r = alloc(65536); }
region_init(r);

let sb = strbuf_new(r, 4);
strbuf_append(sb, "count=");
strbuf_put_i64(sb, 42);
let text = strbuf_finish(sb);       // "count=42"

let m = map_new(r, 16);
map_put(m, "a", 1);
let v = map_get(m, "a", 0);        // 1
```

The map does not copy keys: a key must outlive the map (a literal, a caller buffer, or another
region block). Iteration is explicit: `map_next(m, start)` returns the next used slot, and
`map_key_at` / `map_val_at` read it. This avoids function pointers and closures, which v0 does
not have. Operations revalidate slice lengths, header capacities, cursors and live/tombstone
counts before touching memory; malformed headers trap instead of wrapping. Because the handle
is still a `u8[]`, safe code can corrupt its bytes, so treat it as unique storage and keep
borrowed keys valid; see [`memory-safety.md`](memory-safety.md).

---

## 10. Environment access (`lib/env.zcr`)

The process environment is a **borrowed, read-only** block in the initial stack. The file exposes three functions:

| Function | Returns |
|---|---|
| `env_count(sp)` | number of `KEY=VALUE` entries |
| `env_get(sp, key)` | `str` pointing at the value, or `0` when the key is absent |
| `env_has(sp, key)` | `1` / `0`; an empty value still counts as present |

`sp` is the second hidden parameter of `main(hp, sp)`. v0 has no global `environ`, so the caller threads
`sp` explicitly; the layout is the entry stack already used by `zcr_argc` / `zcr_argv`:

```
[sp]                 argc
sp + 8 + i * 8       argv[i]
sp + 16 + argc * 8   envp[0]
...                  "KEY=VALUE" pointers, terminated by NULL
```

Nothing is copied or allocated: every returned `str` points into the stack block and lives as long as the
process. There is no setter, no `setenv`/`unsetenv`, and no ownership to hand back.

The key is the name only, without `=`. A null key returns `0`; an empty key is legal and only matches an
entry whose first byte is `=`. An empty value (`"KEY="`) is the empty string, distinguishable from a
missing key (`0`). A value may contain `=`; only the first one separates key from value. `tests/env.zcr`
pins these boundaries down, including a child process with a crafted `envp`.

`sp` is a raw entry-stack address. `0` and negative values are treated as an empty environment; any other
invalid address is undefined and may fault. Pass the `sp` that `main(hp, sp)` received.

## 11. Slice I/O (`lib/sliceio.zcr`)

This lives in its own file: `lib/io.zcr` is included by `examples/hello.zcr`, and the frozen
Python seed compiler only parses the anchor-era syntax (no parameter annotations, no return
types). The slice API needs typed byte view parameters, so it cannot share that file until the
seed is rebaselined.

`io_read(fd, buf: u8[])`, `io_write(fd, buf: readonly u8[])` and `io_write_all(fd, buf: scoped readonly u8[])` take the
slice; the address is derived inside one `unsafe { ... }` block, so a `--safe` program never
names a pointer. The return value is the syscall's: bytes transferred, or the negative errno.

- `io_read` / `io_write` are one call each; a short write is reported as-is.
- `io_read_all(fd, buf)` reads through EOF or returns a negative errno. It retries
  `EINTR`; an exactly full slice succeeds if the next read reaches EOF. If there is
  another byte, it is consumed into private scratch and the result is `IO_TOO_LARGE`
  (-34). This probe happens even for an empty slice. The caller still owns the descriptor.
- `lib/readfile.zcr` exposes `fl_get(path, buf)` on top of the same loop and closes
  its own descriptor. `lib/file.zcr` still provides `fl_get` through its include.
- `io_write_all` retries the remaining tail after a short write and retries `EINTR`; any other
  error stops and returns it.
- The one-call read/write and `io_write_all` return 0 for an empty slice without a syscall.
- `examples/io.zcr` is the `--safe` acceptance case: one `unsafe { alloc }` for the buffer,
  everything else passes byte views (`readonly u8[]` for writes). `tests/io.zcr` feeds it a pipe and checks the echo, the short
  read/EOF pair, a 256 KiB `io_write_all` through a pipe whose reader is a child, and the
  negative errno on a closed descriptor.

### Reading bytes (`std.io`)

`io::STDIN`, `io::STDOUT` and `io::STDERR` are the portable descriptors
`0`, `1` and `2`.

`io::read(fd, buffer: u8[]) i64` performs one read of up to `len(buffer)`
bytes into a writable byte view. It returns the number of bytes read, `0` at
EOF, or a negative errno. It may return fewer bytes than requested (a short
read from a pipe or terminal), so continue with a subview of the remaining
buffer until the desired count or EOF is reached and retry `-4` (EINTR). An
empty buffer returns `0` without a syscall. `io::read` is the public checked
wrapper over the same one-call `read_view` operation; `lib/sliceio.zcr`'s
`io_read` has the same short-read behavior, while `io::write_all` retries
short writes as documented below.

### Command-line arguments (`std.args`)

`use std.args` provides checked access to the process argument vector:

| Function | Result |
|---|---|
| `args::count()` | i64 argument count, including `argv[0]` when present |
| `args::get(index)` | borrowed process-lifetime `str`, or null `0` when out of range |

Index `0` is the program name when present. `args::get` returns a null `str`
for negative or out-of-range indices; test `text == 0` when absence matters
(empty strings are distinguishable). Use `str_view(args::get(i))` directly as
a `scoped readonly u8[]` argument for checked byte access; the backing lives
for the process lifetime. See [Runtime text as read-only bytes](#runtime-text-as-read-only-bytes).

### Writing text to the standard streams (`std.io`)

`io::print(text: str)` and `io::eprint(text: str)` write text to standard
output and standard error without adding a line ending.
`io::println(text: str)` and `io::eprintln(text: str)` write to standard
output and standard error respectively, equivalent to `io::write_line(fd,
text)` on the corresponding descriptor. All four return 0 on success or a
negative I/O error. The line forms append one LF byte even for empty text
and never remove a preexisting newline. With an ordinary `str` argument
there is no formatting, heap allocation, or extra flush. The text and LF
are not atomic: a write failure may leave a prefix on the stream.

### Writing byte views (`std.io`)

`io::write(fd, buffer: readonly u8[]) i64` performs one write and returns the
number of bytes accepted, which may be shorter than `len(buffer)`, or a
negative errno. An empty view returns `0` without a syscall.

`io::write_all(fd, buffer: scoped readonly u8[]) i64` writes the entire view,
retrying short writes and `-4` (EINTR). On success it returns the number of
bytes written, which is exactly `len(buffer)` (and `0` for an empty view,
without a syscall). Any failure returns the negative errno; bytes before the
failure may already have been written, so compare the result with
`len(buffer)` (or check `< 0`) rather than assuming failure means no output.
It accepts the same read-only byte views as `io::write`, including string
views and slices. See §3.29 for f-string output, which is not a byte-view
write.

#### f-string formatted output (`std:io`)

The text argument of `io::print`, `io::println`, `io::eprint`, `io::eprintln`,
`io::write_text(fd, ...)` and `io::write_line(fd, ...)` may be an f-string
template such as `f"x = {x}, ok = {ok}"` (see language specification §3.29).
An f-string is a format-output template, not a `str` value: assigning it,
returning it, or passing it to another function is a compile-time error.
The sink must resolve to the standard `std.io` module (`use std.io`),
not a local module with the same name. Raw `str`
arguments retain the behavior above; `"x = {x}"` remains a literal string.
`io::write_all`, `io::write_bytes_line`, `io::read`, and the sockets/file
helpers are unchanged. The same template syntax also appends directly to a
`Text` or `owned_bytes` owner with `text_append(owner, f"...")` and
`bytes_append(owner, f"...")`; those builder destinations do not require
`use std.io` for integer/bool/str placeholders and follow the validation,
atomicity and literal-NUL rules in §3.29 and owned-text/owned-byte-buffer.md.

- **Supported static types.** `i8`, `i16`, `i32`, `i64` format as signed
  decimal (including the `i64` minimum); `u8`, `u16`, `u32`, `u64` format as
  unsigned decimal (including high-bit `u64`); `bool` formats as `true` or
  `false`; `str` contributes the bytes before its first NUL (a null `str`
  contributes nothing); `f64` formats its binary64 bit pattern with the
  canonical shortest round-trip decimal kernel `lib/f64_format.zcr` (`nan`,
  `inf`, `-inf`, `0`, `-0`, fixed notation for `-4 <= E <= 15`, otherwise
  lowercase scientific); `f32` formats its binary32 bit pattern with the
  canonical shortest round-trip decimal kernel `lib/f32_format.zcr` (`nan`,
  `inf`, `-inf`, `0`, `-0`, fixed notation for `-4 <= E <= 8`, otherwise
  lowercase scientific, at most 15 bytes). `f64` and `f32` are accepted only
  on targets where their ordinary source type is available; the bit-pattern
  kernels themselves are target-independent. Unsupported static types
  (pointers, structs, enums, arrays, slices, or untyped expressions)
  are rejected at compile time. There are no format
  specifiers: no `{x:d}`, colon syntax, width, alignment, precision,
  hex/binary conversion, `!` conversion, or printf-style specifiers. Literal
  text escapes follow ordinary string rules; `{{` and `}}` emit literal
  braces; `f""` and text-only templates are valid.
- **Evaluation and output order.** For `write_text` / `write_line`, the
  descriptor expression is evaluated first. All placeholder expressions are
  then evaluated once, in source order left to right, before any output from
  the template is written. Finally, literal and formatted-value segments are
  written left to right, followed by one LF for `println`, `eprintln`, and
  `write_line`. A placeholder expression that itself writes output therefore
  emits before the outer template's first literal segment.
- **Status and errors.** The call returns the same status as the current
  `std.io` text writes: 0 on success or a negative I/O error. Segments are
  written sequentially with the normal short-write and `EINTR` handling;
  the first failing write is returned, later segments and the final LF are
  not attempted, and a prefix may already have been written. Text and LF are
  not atomic. An empty template with no line ending performs no I/O and
  returns 0. Literal segments and interpolated `str` values contribute the
  bytes before the first NUL, the same text rule as `io_write_str`.
- **Lowering.** Placeholder expressions are formatted by type-directed
  helpers using small stack buffers and written directly to the descriptor.
  `f64` values are converted with `f64_to_bits` and written through
  `f64_format::write_bits` (see [f64.md](f64.md#binary64-decimal-formatting-kernel)),
  while `f32` values pass the low 32-bit pattern from `f32_to_bits` to
  `f32_format::write_bits` (see [f32.md](f32.md#binary32-decimal-formatting-kernel)).
  Both kernels use bounded stack big integers and no floating-point arithmetic or libc formatting;
  `use std.io` supplies both internal providers and their shared `shortest_decimal.zcr`
  include. These formatting kernels stay internal to `std.io` rather than being public
  `std.f64_format`/`std.f32_format` modules; direct low-level kernel use remains available
  through the explicit local module form with `--module-source`. There is no runtime
  format-string parser, no intermediate formatted-string allocation, no varargs ABI, and
  no `std.fmt` module required. Existing `io::println(str)` / `io::write_line(fd, str)`
  behavior is unchanged.

### Writing a byte view as a line (`std.io`)

`io::write_bytes_line(fd, buf: scoped readonly u8[])` writes the entire view, then
exactly one LF, including for an empty view. It preserves embedded NUL
bytes and accepts `text_view(owner)` without copying or allocating a
newline-extended buffer. The call returns 0 on success or a negative
errno. It retries interrupted and short writes, treats zero progress as
`-5`, and does not attempt the LF if writing the body fails. The two
writes are not atomic: a failure can leave a written prefix.

Use `io::write_all` without a line ending, or `io::write_line` for a
NUL-terminated `str`.

### Checked file I/O and automatic close

Use `let file = file_open_read(path)` in a checked function. Read into a
writable byte view with `file_read(file, buffer)`; it returns bytes
read, zero at EOF with a nonempty view, or a negative error (including a
failed open). Successful opens close automatically on return. If you need
to release the file earlier, use `file_close(file);` or bind the result with
`let status = file_close_checked(file);`. Open for writing with the explicit
`file_open_append(path, mode)` or `file_open_truncate(path, mode)` policy, then
use `file_write` for one transfer or `file_write_all` for the whole view.
The compiler rejects copying, misuse of the open mode, reuse after close,
and double close. A direct helper can borrow the File for the duration of a
call with `mut File(read)` or `mut File(write)`; the caller keeps ownership.
Use a checked `Result<T,i64>` function and direct File call bindings with
`?` to propagate exact errors with the same automatic cleanup. See
[the File contract and examples](owned-file.md). Keep numeric descriptors for borrowed streams or
[explicit raw handle ownership](raw-handle-authority.md).

### Runtime text as read-only bytes

A checked script can reuse the bytes from an argument without a scratch
copy: `let text = args::get(1);` then `find(str_view(text))`, where `find`
takes `scoped readonly u8[]`. See the [proven backing and scope rules](v0.md).
An out-of-range `args::get` remains null; the view has zero bytes, just as
for empty text. Test `text == 0` first if absence matters. Direct `text[i]`
subscripting on a `str` is a raw pointer operation and requires `unsafe` in
checked mode; use `str_view(text)` with `scoped readonly u8[]` instead.

### Buffered input by physical line

Use `use line_reader` with `--module-source lib/line_reader.zcr` for
[`lib/line_reader.zcr`](../lib/line_reader.zcr), which uses a caller-owned descriptor,
read buffer, and destination buffer. For a checked readable File, use
`init_file()` and `next_file(mut reader, mut file, scratch, out)` instead; both
fixed APIs share the same line framing, and the loan cannot close the file.
The reader reports LF, CRLF, and unterminated
records and drains oversized records before reporting them. See the
[line-reader examples](../experiments/line-reader/README.md) for the API,
capacity and recovery contract.

For automatic output growth, call
`next_growing(mut reader, scratch, mut output)` with a local owned byte
buffer. The buffer keeps capacity between lines; use `owned_bytes(limit)`
to set an allocation capacity ceiling. For an explicit per-call payload
ceiling, use `next_growing_limited(mut reader, scratch, mut output, limit)`
with a raw stream, or `init_file()` and
`next_growing_file(mut reader, mut file, scratch, mut output, limit)`.
The file form borrows a readable File, never closes it, and shares framing
with the raw-stream form. Both limited APIs exclude LF/CRLF, count a bare
CR as data, and reject a negative limit before I/O or output mutation.
Use `MAX_LINE_BYTES` when no policy ceiling is needed. The payload limit
does not cap retained buffer capacity. Success returns bytes in that owner
without borrowing or transferring it. Blank lines, physical endings, EOF
and EINTR retry behave just like the fixed reader.

The growing reader never returns an incomplete line. A capacity or
representational limit reports `Failed(-34)`; an allocator or non-EINTR
read error reports its negative status. These failures terminate this
reader without draining the failed line; a nonseekable source cannot
recover it by using a bigger buffer afterward. An invalid cursor or
scratch is rejected before mutating an otherwise valid output.
The [growing reader examples](../experiments/growing-line-reader/README.md)
describe usage, probe protocol and benchmark methodology.

## 12. File metadata (`lib/stat.zcr`)

`st_mode`, `st_size`, `st_mtime`, `st_nsec`, `is_dir` and `is_file` wrap `sys_stat`.
The 32-byte record (mode / size / mtime sec / nsec) is the IR contract; the raw call and the
record stay inside one unsafe block per wrapper, so a `--safe` caller passes a path and gets
an i64 (negative = errno). `examples/stat.zcr` is the safe acceptance case; `tests/stat.zcr`
covers a regular file, a directory, a missing path and nanoseconds.

The primitive is the first **normalized** entry in the syscall table: one IR name, while each
backend copies the four fields out of its own target structure (Linux `stat`, Darwin
`stat64`).

### Checked byte views (`lib/bytes.zcr`)

Use `use bytes` with `--module-source lib/bytes.zcr` for
[`lib/bytes.zcr`](../lib/bytes.zcr). Every input is a `scoped readonly u8[]` view
(slices, fixed arrays, literals, `text_view`, or forwarded scoped parameters),
so no helper copies, allocates, or returns a view; spans are offsets into the
caller's original bytes.

- `bytes::equal(a, b)` / `bytes::compare(a, b)` test byte equality and
  unsigned lexicographic order (`-1`, `0`, `1`).
- `bytes::starts_with(src, prefix)` / `ends_with(src, suffix)` test prefixes
  and suffixes.
- `bytes::find_byte(src, byte)` / `find_byte_from(src, start, byte)` /
  `rfind_byte(src, byte)` locate one byte; `find(src, needle)` /
  `find_from(src, start, needle)` locate a byte substring. Missing or invalid
  starts return `-1`; an empty needle is found at any valid start.
- `trim_left(src, byte)` / `trim_right(src, byte)` return the first kept
  offset and the one-past-last kept offset after stripping matching bytes;
  `trim_ascii_left` / `trim_ascii_right` strip space, tab, LF and CR.
- `quoted_len(src)` returns the byte count of a double-quoted C/Zincar-style
  escaped rendering (`\"`, `\\`, `\0`, `\t`, `\n`, `\r`, or lowercase `\xhh`
  for other control/high bytes; printable ASCII unchanged). `quote_into(out,
  src)` writes it into a caller `u8[]` and returns the byte count, or `-34`
  without modifying `out` when too small.
- `to_str(out, src)` copies arbitrary bytes and appends a NUL terminator; it
  returns the source byte count or `-34` without modifying `out` when it cannot
  hold the terminator. Embedded NULs are copied, but ordinary `str` operations
  still stop at the first one.

These are checked convenience operations over existing `readonly T[]`/`scoped readonly u8[]`
and `Text` views; they add no new lifetime model and require no `unsafe`.

### Checked lexical path bytes

Use `use path_bytes` with `--module-source lib/path_bytes.zcr` for
[`lib/path_bytes.zcr`](../lib/path_bytes.zcr). Its
`basename(style, input)` and `extension(style, input)` return a scalar
`Part.Span(offset, length)` into the input, `Part.None()` if absent, or
`Part.Invalid()` for rejected bytes/prefixes. No view escapes. The
`join(style, out, left, right)` API writes only path bytes (no NUL
terminator) into a caller-owned writable buffer and returns their count.
The caller can pass a scoped text view such as `str_view(args::get(i))`
as input. No function opens files, allocates, changes working directory,
or converts path bytes into a `str`. All three operations reject embedded NUL in the supplied bytes.

| Rule | `Style.Posix()` | `Style.Windows()` |
| --- | --- | --- |
| Separators | `/` only; backslash is an ordinary byte | Both `/` and backslash |
| Inserted join separator | `/` | Backslash, except after a bare drive such as `C:` |
| Anchored right operand | Leading `/` | A leading separator (including current-drive root), drive-qualified path, or UNC path |
| Basename root | A separator-only path has no basename | Separator-only root, bare drive, drive root, or a complete UNC share root has no basename |

Trailing separators are ignored for basename/extension. Windows
`C:leaf` is drive-relative, not `C:\leaf`; joining `C:` with `leaf`
preserves that difference. A UNC prefix begins with two separators and
must have a nonempty server and share separated by one separator.
Both separator spellings may be mixed. Incomplete UNC and the device
prefixes with one-byte server `?` or `.` are rejected. For
`C:/dir` joined with `leaf`, the inserted separator is a backslash;
existing bytes are not respelled. Neither style resolves symlinks,
eliminates `.`/`..`, or collapses repeated separators. This is not a
containment check or a guarantee that the operating system accepts the path.

An extension excludes the dot and is taken only from the basename.
Leading dots alone do not start an extension: `.env` and `..cache` have
none, but `.config.toml` has `toml`. `name.` has an empty extension;
`.`, `..`, and dot-only names have none. Offsets and lengths count
bytes; the utilities do not validate text encoding.

An empty join side adds no separator; a nonempty left side does not
silently disappear when the right side is anchored. Join rejects that case,
embedded NUL, invalid Windows prefixes, and output overlap with either
input (`-22`); insufficient output space returns `-34`. Inputs may
overlap one another. On failure, output is unchanged; on success, the
untouched tail keeps its contents. For ordinary fixed-buffer use, the
two input lengths plus room for one separator is a sufficient capacity
if those lengths fit; a short buffer can be replaced and retried with
no partial data to undo. This first API is the precise, allocation-free
layer. An automatically growing path owner can be added separately
without changing this contract. The legacy `lib/path.zcr` helpers
retain their existing rules and interfaces.

## 13. Directory listing (`lib/dir.zcr`)

`dr_init(h, path, buf)` uses `sys_open_dir` and stores fd/buffer/capacity in the caller's 48-byte
handle; `dr_next` refills through `sys_getdents` when the buffer is exhausted and walks the packed
`[namelen][type][name][NUL]` stream. `dr_name` and `dr_type` describe the current entry, `dr_name_is`
compares its name, and `dr_close_raw` clears the recorded handle before closing the fd.
The packed name field is one byte long. An unrepresentably long name is an
explicit `-36` error, not a truncated entry; on native Darwin, treat
such a failed batch as terminal. A regular file or a final link is
rejected at directory-open. Ordinary file open does not change.

`dr_close` is an unsafe legacy alias. The state is not an opaque owner and its bytes can encode
arbitrary addresses or handles, so **all** these operations require an explicit unsafe context in
checked code, even though they accept slices. Treat the state as unique storage; do not edit or
copy it. Types keep the shared BSD/Linux `DT_*` values (4 directory, 8 regular file, 10 symlink,
0 unknown). [The directory example](../examples/dir.zcr) shows the raw calls inside checked code.
`tests/dir.zcr` covers the packed stream and the caller-owned state API.

## 14. Current directory (`lib/cwd.zcr`)

`cw_get(out)` returns the length of the absolute path it wrote into `out` (excluding the NUL), or a
negative errno; `cw_str(out)` is the `str` view of the same buffer. Both refuse a buffer below
1024 bytes: macOS' `F_GETPATH` always writes `PATH_MAX`, and the primitive enforces the same
minimum on every target, so a `--safe` caller never has to know which target it runs on.
`examples/cwd.zcr` is the safe acceptance case; `tests/cwd.zcr` checks the raw call, the facade
and the `--safe` caller.

## 15. Whole-file writes (`lib/file.zcr`)

`fl_put(path, mode, data)` creates or truncates `path`, writes every byte, and closes; it returns
0 when the file is complete and closed, otherwise the first negative errno (a write that ends
short without an error is `-5`, EIO — the file exists but is not what the caller handed over).
`fl_put_str` is the same for a string body: a `readonly u8[]` cannot be built from a `str` variable, so
it walks the bytes with the same retry rule as `io_write_all`. `FILE_READ` (0644) and
`FILE_RUN` (0755) name the two permission sets the build needs; the umask still applies.
The primitive is `sys_create(path, mode)`: Linux uses its `creat` syscall, macOS (which has none)
uses `open(path, O_WRONLY|O_CREAT|O_TRUNC, mode)`. `sys_open` keeps its two arguments and its
three non-creating flags, so creation has exactly one spelling. `examples/write.zcr` is the safe
acceptance case; `tests/file.zcr` checks the raw call, truncation, the mode, the failures and
the `--safe` caller.

`fl_append(path, mode, data)` and `fl_append_str(path, mode, s)` append on top of
`sys_open_append(path, mode)`: the file is created in place when absent (mode applies only on
creation), existing bytes are preserved, and the OS positions every write at the current end
using `O_APPEND` on Linux/macOS and `FILE_APPEND_DATA` on Windows — never a userspace
seek-and-write pair. They return 0 or the first negative errno (a short write without an error
is `-5`, EIO). There is deliberately no atomicity promise across multiple writes: a slice may
be split by the write-all loop, and concurrent writers can interleave between separate write
calls. The shared test `tests/fixtures/append.zcr` + `tests/append.py` (run by
`tests/core_acceptance.py` on Linux, macOS and Windows) covers first creation, preserving
existing bytes, two processes appending short records, and I/O errors; `tests/file.zcr` checks
two append handles on the same file and the safe facade. The IR interpreter implements the same
primitive (`os.open(..., O_APPEND)` on POSIX; on Windows `CreateFileW(OPEN_ALWAYS,
FILE_APPEND_DATA, ...)` wrapped with `msvcrt.open_osfhandle` in binary mode without CRT
`_O_APPEND`, joining the normal fd lifecycle); `tests/fixtures/append_ir.ir` +
`tests/append_ir.py` run two real interpreter processes concurrently and verify the original
binary prefix and every record byte-for-byte, plus a missing-parent `-ENOENT` failure.

`fl_get(path, buf)` is the read side: it fills `buf` and returns the byte count, and a file that
does not fit returns `-34` (ERANGE) rather than a silently truncated read — a full buffer is
disambiguated by one extra byte read into a scratch slice. `fl_move(from, to)` is `sys_rename`,
which is POSIX rename on both targets (Linux 82, Darwin 128): atomic within a filesystem and
replacing `to` when it exists. `examples/rename.zcr` is the safe acceptance case;
`tests/fs.zcr` checks the move, the replacement, the failures and the read fit rule.


### Atomic whole-file replacement (POSIX)

Include `lib/atomic_file.zcr` for
`fl_replace_atomic(path, mode, bytes) -> FileReplace`. This path-based
operation creates a new sibling file exclusively, writes all bytes to it,
closes it once, then performs one same-directory rename. Empty byte slices
produce an empty file. On a supported local filesystem with ordinary POSIX
rename semantics, a reader opening the destination sees the old or the
complete new file, never the staged prefix. Existing open descriptors can
still read the old inode. Concurrent successful writers may replace each
other; this is not compare-and-swap or an append operation.

- The caller must control the destination parent directory and its path
  resolution, and keep the working directory stable for relative paths. This
  is not a defense against an attacker renaming or replacing the parent or
  staged entries. The destination basename may be a symlink; rename replaces
  that entry, not its referent.
- Mode is 0 through 511, subject to umask. The new inode has its own mode and
  metadata; prior permissions, ACLs, ownership, timestamps and hard links are
  not copied. Staging names are not secret, and staging bytes may be visible to
  readers allowed by the effective mode and directory permissions. A path
  that does not fit the 4096-byte scratch including its terminating NUL
  returns `Invalid(-34)`; the OS may reject shorter paths too. Invalid
  destination syntax or mode returns `Invalid(-22)`.
- `Replaced()` is the committed result. `Collision()` reports exhaustion of
  a bounded sequence of non-destructive name attempts. A collision is not
  interpreted as permission to open, truncate or unlink the existing entry.
  `CreateFailed(errno)` reports other create failures with no file owned.
- `WriteFailed(errno, cleanup)`, `CloseFailed(errno, cleanup)` and
  `RenameFailed(errno, cleanup)` distinguish the primary failure. Write
  retries interruptions and positive short writes; zero progress is `-5`.
  Close is not retried and cannot override a prior write error. Cleanup is
  zero if the temporary was removed or a negative errno if removal failed.
  Write/close failures never attempt publication.
- There is no synchronization of the file or directory. This is atomic
  visibility, not crash durability; an interruption or failed cleanup can
  leave a sibling file behind. Remote filesystems with ambiguous rename
  errors do not inherit the local-filesystem guarantee.
- Windows x64 native and Windows IR are unsupported and return
  `CreateFailed(-38)` for valid input, without opening or removing anything.
  The Windows ARM64 backend does not provide the required path syscalls.
  The helper does not substitute truncate-and-write. `fl_put`,
  `fl_move` and the explicit file APIs remain available.

## Growable path lists (`lib/pathlist.zcr`)

Pass a zero-initialized `[PATHLIST_CELLS]i64` to `pathlist_push`. The
collection copies each nonempty, NUL-free byte path and preserves duplicates.
`pathlist_sort` orders complete paths by unsigned byte order in place.
`pathlist_len` exposes the number of entries; `pathlist_get` borrows a
NUL-terminated `str` or returns null for an invalid index.

Storage is two anonymous mappings, one for the packed paths and one for their
offsets. Both grow geometrically as needed, with overflow checks and a
negative result for allocation failure. Relocating bytes does not invalidate
the stored offsets. Borrowed strings cannot be kept across an append or
release. An append failure leaves the previous entries valid and can still
have grown either mapping, so take new views even after a failed append.
Release once through `pathlist_release`; the helper attempts both mappings,
and a failed OS release leaves the failed mapping recorded for a retry.
The mappings are demand-backed by the native OS; the tests' IR interpreter
uses fixed linear memory. In particular, these are not allocations in a
helper's stack frame or in the existing fixed `region` arena.

Treat the handle as unique storage, not as a copyable record to edit.
The mapping/address operations therefore use explicit `unsafe` at
call sites even in a `--safe` application. There is no new ownership system.

## 16. Locking (`std.lock`)

`use std.lock;` exposes the minimal process-local exclusive lock contract needed by
operation locks used to serialize application updates. There are no public operation flags and no
flock argument spelling in this API:

```zincar
module lock;
pub enum Acquire { Acquired(i64), Busy, Error(i64) }
pub fn try_acquire(path: str) Acquire;
pub unsafe fn close_raw(handle: i64) i64;
pub unsafe fn close(handle: i64) i64;  // legacy alias
```

- `try_acquire(path)` is **non-blocking** and tries one exclusive lock on an open file
  description. It opens the file in place, creating it with mode 0600 if absent, and never
  truncates or replaces it.
- `Acquired(handle)` means this process holds a reference to the locked open file
  description. Keep the handle open for the lifetime of the lock; call `unsafe { lock::close_raw(handle); }`
  to release this descriptor.
- `Busy` means another open file description currently holds the exclusive lock. It is never
  returned for an open/create/lock I/O failure.
- `Error(code)` means a real I/O error (negative errno; e.g. `-2` for a missing parent
  directory, `-13` for denied access, `-14` for a null path/buffer). It is always distinct
  from `Busy`.
- The lock lives on the opened **file description**, not on path existence. It is released only
  when the **last descriptor referring to that shared description** closes: via
  `unsafe { lock::close_raw(handle); }`, when every process holding a duplicate exits (including forced
  termination), or by close-on-exec at exec. On POSIX, `fork` duplicates the descriptor into
  the child (the same open file description); `O_CLOEXEC` closes it only when the child calls
  `exec`, not at `fork`. If a forked child survives the parent with the descriptor still
  open, the lock remains held until that child closes it or execs; the parent exiting alone is not
  release. Windows handles are created non-inheritable, and closing or terminating the owning
  process closes its handle and releases the lock. The lock file is never unlinked to unlock and
  remains on disk after release.
- The primitive `sys_lock_open(path, out)` returns 0 (acquired, handle in `out`), 1 (busy), or a
  negative errno. Linux and macOS use `open(O_RDWR|O_CREAT|O_CLOEXEC, 0600)` plus non-blocking
  `flock` (Linux syscall 73, Darwin syscall 131); Windows uses
  `CreateFileW(OPEN_ALWAYS)` with read/write/delete sharing and
  `LockFileEx(LOCKFILE_EXCLUSIVE_LOCK|LOCKFILE_FAIL_IMMEDIATELY)` on one byte. Closing the last
  descriptor of the open file description releases the lock on every target. The handle is not
  inherited across exec (POSIX `O_CLOEXEC`; Windows non-inheritable handle).
- Shared locks, blocking waits/timeouts, retries, lock-file content, and cross-host/distributed
  locking are deliberately outside this contract. Callers that need retries use their own clock.
- The shared two-process test `tests/fixtures/lock.zcr` + `tests/lock.py` (run by
  `tests/core_acceptance.py` on Linux, macOS and Windows) verifies contention (`Busy`), explicit
  handle close and reacquire while the holder lives, clean single-process exit release,
  forced-termination release/reacquire with the lock file still present, and `Error` vs
  `Busy` distinction. `tests/fixtures/lock_ir.ir` + `tests/lock_ir.py` run the same
  contention/reacquire checks through the IR interpreter (including Windows), with the ctypes
  `WinDLL(..., use_last_error=True)` path so `ERROR_LOCK_VIOLATION` maps to `Busy` rather than
  `Error`. An isolated external application regression also checks that a worker
  does not keep the operation lock after exec when the descriptor uses `O_CLOEXEC`,
  while the parent holds the lock during startup and releases it afterward.


## 17. Time (`std.time`)

Write `use std.time`. See the [time design](time.md) for the stage 1 range,
clock domain, suspend behavior and the supported UTC/RFC 3339 profile.

| API | Result |
| --- | --- |
| `monotonic_ns()` | Legacy i64 nanosecond clock reading, or negative errno |
| `now()` | `Instant` in the monotonic clock domain |
| `duration_ns(n)`, `duration_us(n)`, `duration_ms(n)`, `duration_seconds(n)` | Checked `Duration` |
| `duration_as_ns(d)`, `duration_as_us_floor(d)`, `duration_as_ms_floor(d)`, `duration_as_seconds_floor(d)` | Nonnegative i64 count, or a negative error |
| `duration_add(a, b)`, `duration_sub(a, b)` | Checked `Duration` |
| `instant_add(t, d)`, `instant_sub(t, d)` | Checked `Instant` |
| `duration_since(end, start)`, `elapsed_since(start)` | Checked `Duration` |
| `sleep_for(d)`, `sleep_until(deadline)` | 0 on success, negative error on failure |

Each nominal enum has `Ok(i64)` and `Error(i64)` cases. Use the public
operations to obtain values. Library-generated error values are `INVALID`
(-22, negative duration or malformed value), `UNDERFLOW` (-34, negative
difference or instant before the origin), and `OVERFLOW` (-75, sum or
scaling outside the range). Clock and wait failures propagate negative
platform errno values. Check for negative scalar results before using them
as counts. Where two inputs carry errors, arithmetic propagates the left
input first. Duration and Instant arithmetic uses no heap allocation.

For a monotonic timeout, save one deadline and reuse it across retries.

~~~zincar
use std.time;

fn main() i64 {
    let deadline = time::instant_add(time::now(), time::duration_ms(200));
    let status = time::sleep_until(deadline);
    if (status < 0) { return 1; }
    return 0;
}
~~~

The wait primitive parks the thread with a bounded relative interval via
`poll(NULL, 0, ms)` on Linux and Darwin or `Sleep(ms)` on Windows. The
deadline policy is shared by native, LLVM and interpreter builds and works
with one-millisecond request granularity. The raw primitive's argument
must be in 1–60,000 milliseconds. An out-of-range i64 returns -22 before entering the OS. An interrupted park (`-EINTR`) is
retried against the original deadline.

Native Linux x86-64, macOS arm64 and Windows x64 are covered by core
acceptance. Linux x86-64 and macOS arm64 also execute both default and
optimized LLVM builds. Windows LLVM and hosted C ABI syscalls are not
supported by the compiler. The same fixtures emit IR using the platform's
compiler and run under the Python IR interpreter. Intel macOS is opt-in,
subject to the compiler's existing target and CI support.

### UTC timestamps and RFC 3339

The calendar API is separate from `Instant`. `utc_now()` reads the
current OS realtime clock; the other operations below do not read it.
Read or provide Unix seconds and nanoseconds as a pair; it is not a count
of nanoseconds since the epoch. Supported dates span Gregorian years
0000–9999, with up to nine fractional digits.

```zincar
pub struct Timestamp { seconds: i64, nanoseconds: i64 }
pub enum TimestampResult { Ok(i64, i64), Error(i64, i64) }
pub enum TimestampFormat { Written(i64), Need(i64), Error(i64) }

pub fn utc_now() TimestampResult;
pub fn timestamp_from_unix(seconds: i64, nanoseconds: i64) TimestampResult;
pub fn parse_rfc3339(src: scoped readonly u8[]) TimestampResult;
pub fn format_rfc3339(value: Timestamp, out: u8[]) TimestampFormat;
pub fn format_rfc3339_offset(value: Timestamp, offset_minutes: i64,
                              out: u8[]) TimestampFormat;
```

`Ok(seconds, nanoseconds)` carries checked components, e.g. match the
parse result and pass `time::Timestamp { seconds: seconds, nanoseconds: ns }`
to either formatter. `Error(code, pos)` uses a zero-based byte position
(`-1` for Unix-constructor errors). Codes are `INVALID` (-22) for malformed
text/fields, `TIMESTAMP_RANGE` (-34), `RFC3339_PRECISION` (-10001),
`RFC3339_LEAP_SECOND` (-10002), and `RFC3339_UNKNOWN_OFFSET` (-10003).
Negative Unix seconds are valid in `Ok`; never interpret them as errors.
`utc_now()` uses `-1` as the error position, including OS read failures
and `WALL_CLOCK_UNSUPPORTED` (-95) on experimental targets without this
clock. The result may repeat or move backward; use monotonic `now()` when
measuring or enforcing elapsed time.

`Written(n)` returns the byte count, excluding any terminator (none is
written). `Need(n)` returns the required size and leaves the whole
destination unchanged, as does `Error(code)`. A caller-provided
`[time::RFC3339_MAX_BYTES]u8` is large enough for every valid timestamp.
UTC formatting uses `Z`; explicit fixed-offset formatting uses ±hh:mm.
Leap seconds and unknown-offset `-00:00` are rejected. A fixed numerical
offset is not a named time zone.

## 18. JSON (`std.json`)

`use std.json;` provides allocation-free JSON scanning, on-demand value
access and structured output in one module. It owns no tree, arena or global
state: every parser result is a small value record pointing into the caller's
UTF-8 input bytes, every iterator is a caller-owned byte handle, and the
writer is a caller-owned cursor record plus caller-owned output/scratch and
bitmap slices.

Scoped source parameters accept both ordinary slices and
`bytes_view(owned_buffer)`. The parser, iterator and writer consume the source
synchronously. The returned `Value` contains offsets, not a retained view.
The slice-returning `string_raw` and `number_raw` require ordinary input.
See [call-scoped read-only views](owned-byte-buffer.md#call-scoped-read-only-view).

```zincar
module json;
pub const MAX_DEPTH = 256;
pub const ITERATOR_BYTES = 64;
pub const WRITER_BYTES = 32;
pub const WRITER_BITMAP_BYTES = 32;
pub const WRITER_FLAG_PRETTY = 1;
pub const WRITER_FLAG_DOTNET = 2;

pub struct Value { kind: i64, start: i64, end: i64, flags: i64 }
pub struct WriterState { used: i64, depth: i64, err: i64, flags: i64 }
pub enum IntValue { Ok(i64), Invalid(), Overflow() }

pub fn parse(src: scoped readonly u8[]) Value;
pub fn is_error(v: Value) i64;
pub fn error_code(v: Value) i64;
pub fn error_pos(v: Value) i64;
pub fn error_message(code: i64) str;
pub fn error_line(src: scoped readonly u8[], pos: i64) i64;
pub fn error_column(src: scoped readonly u8[], pos: i64) i64;

pub fn iter_init(src: scoped readonly u8[], v: Value, it: u8[]) i64;
pub fn iter_next(src: scoped readonly u8[], it: u8[]) Value;
pub fn iter_key(it: u8[]) Value;

pub fn string_escaped(v: Value) i64;
pub fn string_raw(src: readonly u8[], v: Value) readonly u8[];
pub fn string_decode(src: scoped readonly u8[], v: Value, out: u8[]) i64;
pub fn string_eq(src: scoped readonly u8[], v: Value, expected: scoped readonly u8[]) i64;
pub fn number_raw(src: readonly u8[], v: Value) readonly u8[];
pub fn number_i64(src: scoped readonly u8[], v: Value) IntValue;

pub fn writer_init_buffer(st: mut WriterState, seen: u8[], kind: u8[],
                          want: u8[], out: u8[], flags: i64) i64;
pub fn writer_init_stream(st: mut WriterState, seen: u8[], kind: u8[],
                          want: u8[], fd: i64, scratch: u8[], flags: i64) i64;
pub fn writer_begin_array(st: mut WriterState, seen: u8[], kind: u8[],
                          want: u8[], out: u8[], fd: i64) i64;
pub fn writer_end_array(st: mut WriterState, seen: u8[], kind: u8[],
                        want: u8[], out: u8[], fd: i64) i64;
pub fn writer_begin_object(st: mut WriterState, seen: u8[], kind: u8[],
                           want: u8[], out: u8[], fd: i64) i64;
pub fn writer_end_object(st: mut WriterState, seen: u8[], kind: u8[],
                         want: u8[], out: u8[], fd: i64) i64;
pub fn writer_key(st: mut WriterState, seen: u8[], kind: u8[], want: u8[],
                  out: u8[], fd: i64, key: scoped readonly u8[]) i64;
pub fn writer_string(st: mut WriterState, seen: u8[], kind: u8[], want: u8[],
                     out: u8[], fd: i64, s: scoped readonly u8[]) i64;
pub fn writer_string_verbatim(st: mut WriterState, seen: u8[], kind: u8[], want: u8[],
                              out: u8[], fd: i64, s: scoped readonly u8[]) i64;
pub fn writer_number_raw(st: mut WriterState, seen: u8[], kind: u8[], want: u8[],
                         out: u8[], fd: i64, raw: scoped readonly u8[]) i64;
pub fn writer_i64(st: mut WriterState, seen: u8[], kind: u8[], want: u8[],
                  out: u8[], fd: i64, v: i64) i64;
pub fn writer_bool(st: mut WriterState, seen: u8[], kind: u8[], want: u8[],
                   out: u8[], fd: i64, v: i64) i64;
pub fn writer_null(st: mut WriterState, seen: u8[], kind: u8[], want: u8[],
                   out: u8[], fd: i64) i64;
pub fn writer_used(st: mut WriterState) i64;
pub fn writer_error(st: mut WriterState) i64;
pub fn writer_finish(st: mut WriterState, out: u8[], fd: i64) i64;
pub fn write_value(st: mut WriterState, seen: u8[], kind: u8[], want: u8[],
                   out: u8[], fd: i64, src: scoped readonly u8[], v: Value) i64;
```

### Parsing and lifetimes

`parse(src)` validates one complete UTF-8 JSON document and returns a `Value`
whose `kind` is `TYPE_NULL`, `TYPE_FALSE`, `TYPE_TRUE`, `TYPE_NUMBER`, `TYPE_STRING`,
`TYPE_ARRAY` or `TYPE_OBJECT`; scalars and containers carry `[start, end)` byte spans
into `src`. It does not build a tree, allocate memory or copy strings/numbers.
On a syntax error it returns `TYPE_ERROR` with the exact offending byte index in
`start` and an `ERROR_*` code in `flags`. `error_line` and `error_column` count
1-based lines and byte columns. Input must remain alive and unchanged while any
derived `Value`, raw slice or iterator is used.

Strings store their quotes inside the span. If `string_escaped(v)` is zero,
`string_raw` is a borrowed slice of `src` and can be used directly; if it is
one, `string_raw` still contains the original escapes. `string_decode` writes
the decoded UTF-8 bytes on demand and returns their length (or a negative
`WRITER_ERROR_*` code); `len(string_raw(src, v))` is always a sufficient output capacity.
`string_eq` compares a parsed string to an expected decoded byte slice without
requiring a scratch buffer. Escape validation rejects control bytes, invalid
escapes, lone surrogates, malformed surrogate pairs and invalid or overlong
UTF-8; raw UTF-8 is accepted only when it decodes to a Unicode scalar value.
`number_raw` returns the exact valid JSON lexeme without interpreting it.
`number_i64` converts only an integral lexeme in signed 64-bit range and
returns `Invalid()` for fractions/exponents or non-numbers and `Overflow()` for
out-of-range integers. `MAX_DEPTH` limits container nesting to 256 levels.

### Traversal

`iter_init` initializes a 64-byte `ITERATOR_BYTES` handle for an array or
object value; `iter_next` returns each element (or each object value) and
`TYPE_END` when exhausted. For objects, `iter_key` returns the current member key
as a string `Value` immediately after `iter_next`. Iteration rescans the
immediate child span from the input; it keeps only offsets and never allocates
or retains a tree. Treat the handle as unique; reinitialize it for another
container and pass the same `src` used for `parse`.

### Writing

**Migration from #83.** The original #83 writer exposed a 160-byte `u8[]`
handle that stored the output pointer, capacity, fd and three 32-byte dirty
maps, and had no separate string policy or verbatim string call. This revision
replaces that handle with the 32-byte `WriterState` cursor record below; every
call receives the output/scratch slice, `fd` and three independent
`WRITER_BITMAP_BYTES` (32-byte) caller-owned bitmap slices (`seen`, `kind`,
`want`) explicitly. `pretty` is now the `flags` mask documented below
(`0`/`1` remain compact/pretty), and `writer_string_verbatim` plus the
`WRITER_FLAG_DOTNET` policy were added. Parser and read APIs are unchanged.
The shared fixture and `tests/json_writer.py` exercise the new signatures and
compare their output byte-for-byte with a frozen #83 reference.

`WriterState` is a 32-byte cursor record (`used`, `depth`, `err`, `flags`).
State carries no caller pointer, capacity, file descriptor or allocation; the
output (or scratch) byte slice, `fd` and three 32-byte caller-owned bitmaps
(`seen`, `kind`, `want`; one bit per nesting level, the first 32 bytes of each
slice are used) are passed explicitly on every call. `WRITER_BYTES` is the
state record size; `WRITER_BITMAP_BYTES` is the minimum length of each bitmap.
Create an initialized state with `WriterState { used: 0, depth: 0, err: 0,
flags: 0 }` and initialize it through `writer_init_buffer` or
`writer_init_stream`.

`writer_init_buffer` writes directly into the caller's output slice; if it
fills, the writer records `WRITER_ERROR_RANGE`, keeps the bytes accepted so far and
remains failed. `writer_init_stream` writes to a file descriptor through a
caller-owned scratch buffer, flushing short writes and retrying `EINTR`; a
zero-byte write is `-5`, and another write error is stored verbatim as the
sticky negative error. In stream mode `writer_finish` flushes the remaining
bytes; in buffer mode it leaves the bytes in `out`. `writer_used` reports the
persisted cursor (bytes in the output buffer for buffer mode, bytes currently
buffered for stream mode); a flush error leaves that count unchanged.
`writer_error` returns the sticky negative error (or zero).

`flags` is a bit mask: `WRITER_FLAG_PRETTY` (1) selects two-space indented
output with newline-separated members, and `WRITER_FLAG_DOTNET` (2) selects a
System.Text.Json `JavaScriptEncoder.Default`-compatible string policy
(upper-case `\uXXXX` for quotes, HTML-sensitive bytes `<`, `>`, `&`, `'`, `+`
and backtick, and all non-ASCII scalars, surrogate pairs above U+FFFF; short control escapes stay
`\b \t \n \f \r`). With neither bit output is compact canonical JSON.
`writer_key` and `writer_string` validate UTF-8 and in canonical mode escape
quotes, backslashes and control bytes using canonical JSON escapes (`\"`,
`\\`, `\b`, `\f`, `\n`, `\r`, `\t`, and lowercase `\u00xx` for other
control bytes) while leaving non-ASCII UTF-8 bytes intact.
`writer_string_verbatim` writes a UTF-8 string unchanged but rejects quotes,
backslashes and control bytes with sticky `WRITER_ERROR_INVALID`; it is intended for
already-safe preformatted tokens (for example ISO timestamps) and bypasses the
selected string escape policy. `writer_number_raw` accepts only valid
JSON number lexemes. Structure calls serialize arrays/objects: `writer_key`
is valid only inside an object before its value, a value in an object requires
a preceding key, and `writer_finish` requires a completed single root value.

Every writer entry that touches output or bitmaps validates the actual
arguments passed on that call: non-empty `out`, `0 <= used <= len(out)`,
`0 <= depth <= MAX_DEPTH`, bitmaps of at least `WRITER_BITMAP_BYTES` bytes,
and `fd < 0` for buffer mode or `fd >= 0` for stream mode matching
initialization. A violation (for example a trimmed output slice, a short
bitmap, a corrupted persisted cursor/depth or a mode/fd mismatch) records
sticky `WRITER_ERROR_INVALID` and performs no write or bitmap access. Constructors reject
zero-length output/scratch, short bitmaps and negative stream `fd` with
`WRITER_ERROR_INVALID` without modifying the state or bitmaps. Swapping to a longer output
or scratch slice continues at the persisted cursor without copying prior
bytes; swapping to a shorter slice than `used` is rejected as above.

#### Slice overlap contract

Overlap is checked at runtime with the safe `slice_overlaps` byte-range
predicate (no `unsafe`, address cast or allocation). The rule applies to the
**full byte ranges of the slices passed on each call**:

- **Supported**: disjoint ranges, including slices carved from one backing
  array when their half-open byte intervals do not intersect (adjacent ranges
  and zero-length slices are disjoint). `seen`, `kind`, `want` and `out` may
  therefore be separate non-overlapping slices of one array; inputs
  (`key`/`string`/`number_raw` data or `write_value`'s `src`) may share an
  array with `out` or a bitmap only when the intervals are disjoint. Supported
  layouts produce byte-identical output to separate buffers.
- **Rejected with sticky `WRITER_ERROR_INVALID`**: any intersection between any two of
  `seen`, `kind`, `want`, and `out`/scratch (bitmap-bitmap, bitmap-out,
  bitmap-partial-out); any intersection between a read slice (`key`, `s`,
  `raw`, or `write_value` `src`) and `out`/scratch or any of the three bitmaps;
  and `write_value` source/output overlap in every form (same address, source
  before output, output before source, partial/shifted overlap, compact or
  pretty; stream scratch or buffer mode). This includes overlaps that would
  only hit a quote, comma, colon, indentation or pretty newline before the
  source byte is consumed.
- **Error boundary**: constructor overlap failures return `WRITER_ERROR_INVALID` without
  modifying `WriterState`, clearing any bitmap or touching `out`/scratch.
  Operation overlap failures record sticky `WRITER_ERROR_INVALID` (`writer_error`) and
  return it before any output byte (including separators/indent/newline),
  bitmap byte or `fd` flush; `used` and `depth` remain unchanged, previously
  buffered bytes stay in `out`/scratch, and bytes/bitmaps already modified by
  earlier successful calls are not rolled back. Later calls return the sticky
error; `writer_finish` returns it without flushing. Rejecting an overlap
  takes precedence over content validation (UTF-8/number syntax) but an
existing sticky error takes precedence over all checks.

Because the predicate runs per call, swapping slices is re-checked even after
a successful initialization; a caller cannot bypass the rule by exchanging
arguments later. Empty read slices overlap nothing and are accepted at any
non-overlapping address; no data is read from them. Constructors check the
bitmaps against `out`/scratch only (there is no source argument at
initialization); each read call checks its source against the bitmaps and
output. `write_value` still uses checked `slice_copy` internally, but this
no longer implies support for overlapping input/output: overlap is rejected
before parsing/copying writes any byte.

Structure misuse (wrong container close, value without a key, second root
value, unfinished document), invalid UTF-8 (`WRITER_ERROR_UTF8`), invalid raw numbers
(`WRITER_ERROR_INVALID`), output exhaustion (`WRITER_ERROR_RANGE`) and stream write errors are
sticky. Bytes written before a failure remain in `out` (buffer mode) or have
already reached `fd` (stream mode); subsequent calls return the recorded error
without writing. `writer_finish` is required before reusing the output; a
successful finish is idempotent. `write_value` streams a parsed `Value` from
`src` through a writer using one iterator depth level per container on the call
stack, without allocating; canonical re-encoding applies to parsed strings
and whitespace is dropped. An invalid `Value` kind/range/leading byte returns
non-sticky `WRITER_ERROR_INVALID`; a malformed source span that fails while copying records
sticky `WRITER_ERROR_INVALID` after any bytes already written.


The shared test `tests/fixtures/json.zcr` (built `--safe` by
`tests/core_acceptance.py` on Linux, macOS and Windows) covers borrowed and
decoded strings, Unicode and surrogate pairs, UTF-8 rejection positions,
number boundaries, exact diagnostics, depth limits, traversal, buffer/stream
writing, pretty output, sticky writer errors, malformed state/slices,
swapped buffers, overlap rejection, bitmap aliasing and verbatim rejection.
`tests/json_writer.py` compares the migrated writer byte-for-byte with the
original #83 writer (including `write_value`, deep nesting, re-escaping, tiny
scratch, buffer exhaustion and retry) and exercises supported disjoint and
rejected overlapping layouts, bitmap aliasing and stream flush boundaries.


## Checked decimal integers

Use `use decimal` and list [`lib/decimal.zcr`](../lib/decimal.zcr) with
`--module-source lib/decimal.zcr` (or a project manifest). The module
provides `decimal::parse_i64(bytes)` and `decimal::parse_u64(bytes)` for
read-only byte views, including direct `argv_view(index)` and
`bytes_view(owner)` arguments. Parsing borrows the input for the call:
no copy, allocation, terminator scan, or locale rules.

- Signed inputs may start with one ASCII `+` or `-`; unsigned inputs
  accept only ASCII digits. At least one digit is required. Leading zeros
  are accepted. Whitespace, separators, Unicode digits, and trailing bytes
  are not accepted.
- `Value(n)` contains the exact integer. `Overflow()` means the entire
  input matched the syntax but the value was outside the target range.
- `Invalid(offset)` locates the first invalid byte, starting at zero.
  For empty input or a sign without digits, it points just past the input.
  Invalid syntax takes precedence over overflow, even for a long prefix.

```zincar
use decimal

fn positive_count(bytes: scoped readonly u8[]) i64 {
    match (decimal::parse_i64(bytes)) {
        case Value(n) { if (n > 0) { return n; } return -1; }
        case Invalid(_) { return -1; }
        case Overflow() { return -1; }
    }
    return -1;
}
```

## Explicit integer conversion (`lib/checked_int.zcr`)

Use `use checked_int` and list [`lib/checked_int.zcr`](../lib/checked_int.zcr)
with `--module-source lib/checked_int.zcr` (or a project manifest). For a
source of `i64` or `u64`, choose between two operations:

- **Keep only the low bits:** `trunc_<target>` takes the low N bits of the
  64-bit slot and interprets them in the target signedness. `300.trunc_u8()`
  is 44, `(-1).trunc_u8()` is 255, `128.trunc_i8()` is -128 and
  `(-1).trunc_u64()` is the all-ones unsigned value. `trunc_i64`/`trunc_u64`
  preserve all 64 bits with the target signedness. Truncation always succeeds
  and does not trap.
- **Keep the exact value:** `checked_<target>` returns the standard
  `Option<T>` (`use std.option` or an equivalent in-scope `Option<T>`
  enum with `Some`/`None`): `Some(converted)` only if the source's
  mathematical value fits the destination, otherwise `None`. At width N the
  unsigned range is 0 through 2^N−1 and the signed range is −2^(N−1) through
  2^(N−1)−1. Source signedness and width matter: `-1` does not fit any
  unsigned target, a `u64` with its high bit set does not fit `i64`, and
  same-width signedness changes are checked numerically (`u32` above
  `i32::MAX` fails `checked_i32`; negative `i32` fails `checked_u32`). The
  result supports normal `match` and `option::is_some`/`get_or` usage,
  including generic options.

Use `use checked_int` and list [`lib/checked_int.zcr`](../lib/checked_int.zcr)
with `--module-source lib/checked_int.zcr` (or a project manifest) for the
compatibility wrappers:

- `checked_int::i64_to_u8(n)` and `checked_int::u64_to_u8(n)` (and the
  matching `i8/i16/u16/i32/u32/i64` functions) call the corresponding
  `checked_<target>` builtin with the declared source type. They preserve
  the previous public API and Option semantics.
- `checked_int::truncate_i64_to_u8(n)` and
  `checked_int::truncate_u64_to_i8(n)` (covering all `i8/u8`, `i16/u16`
  and `i32/u32` destinations) call `n.trunc_<target>()`. There is no
  same-width truncation helper in the module; use the target builtin
  directly when a same-width bit reinterpretation is required.

Lossless widening such as `u8` to `i64` or `u64` to `u64` needs neither
helper. Lossy narrowing, signedness changes that can lose the value and
integer-to-`bool` conversions are rejected implicitly at every typed
destination (bindings, assignments, parameters, returns, globals, fields,
arrays and enum payloads); migrate deliberately with `checked_*` for
recoverable input/range handling and `trunc_*` for intentional low-bit
packing. Conversion does not change overflow behavior in the expression
evaluated *before* conversion.

## Explicit i64 arithmetic (`lib/checked_int.zcr`)

Use the same `use checked_int` module with `--module-source lib/checked_int.zcr`. For two
signed 64-bit operands:

- `checked_int::checked_add_i64(a, b)`, `checked_sub_i64(a, b)`, and
  `checked_mul_i64(a, b)` return `Some(exact_result)` when the mathematical
  result fits in i64, or `None` on overflow. For example, adding 1 to
  9223372036854775807 or multiplying −2^63 by −1 returns `None`.
- `checked_int::wrapping_add_i64(a, b)`, `wrapping_sub_i64(a, b)`, and
  `wrapping_mul_i64(a, b)` return the low 64 bits of the mathematical result,
  interpreted as a signed two's-complement number. Adding 1 to
  9223372036854775807 returns −2^63.

These helpers do not allocate or require `unsafe`. They only check or
wrap the operation performed on the two supplied i64 values, not the
expressions used to compute the arguments or implicit conversions to
i64. Existing plain i64 `+`, `-`, and `*` still wrap, including under
`--safe`. This API adds neither unsigned arithmetic helpers nor checked
division/remainder.

## Checked UTF-8 (`lib/utf8.zcr`)

The module accepts length-bearing scoped byte views, not C strings. Raw bytes
are allowed at the boundary and checked as they are read; an embedded NUL is
U+0000 rather than a terminator. Callers can pass arrays, byte slices, or
`str_view(...)` of proven backing such as startup arguments. The last form
still measures and stops at the first NUL, per the existing `str` contract.

- `utf8::next(bytes, at)` returns `Scalar(codepoint, next_offset)`,
  `End()` at exactly the input length, `BadOffset()` outside
  `0..len(bytes)`, or `Invalid(byte_offset)`. Start at a scalar boundary;
  a continuation byte at `at` is rejected. This call validates one scalar,
  not the prefix or suffix.
- `utf8::count(bytes)` validates the whole input and returns `Scalars(n)` or
  `Invalid(byte_offset)`. This counts Unicode scalar values, not grapheme
  clusters, display columns, or bytes.
- Invalid offsets are zero-based: report the first offending byte, or
  `len(bytes)` if a legal prefix is cut short. Overlong encodings,
  surrogates, and values above U+10FFFF are invalid. Neither operation
  modifies, allocates, copies, or retains the input. Results contain integers
  only. A successful count does not certify a future view of mutable bytes.

See `examples/utf8-count.zcr` for a checked script. These are scoped
operations, not an owning `Text` type: `str` and its C ABI are unchanged,
and the library does not create any new lifetime or ownership guarantees.

### Copying UTF-8 into an owned buffer

`utf8::append(mut out, src)` (from `lib/utf8.zcr`) validates one complete UTF-8
segment and appends its exact bytes, including NUL. It returns
`Appended()`, `Invalid(offset)`, or `StorageError(code)`. The last two leave
the buffer unchanged. The source can be temporary; the destination holds an
independent copy and grows only as needed. An empty segment is valid. If the
buffer initially contains valid UTF-8, successful appends preserve that
property. Raw byte operations can still invalidate it: this helper does not
introduce a first-class, returnable `Text` type.

For storage that itself guarantees valid UTF-8, see [owned Text](owned-text.md).

## Byte encodings (`std.base64`, `std.percent`)

These are checked, allocation-free byte operations, not text, crypto or URL
parsers. They preserve arbitrary bytes (including NUL), do not validate
UTF-8 and never add a terminator. All writes are to caller-owned byte
slices. Successful calls return the number of bytes written; any trailing
capacity is untouched. A negative result from an encoding/decoding call
leaves the entire destination unchanged. Nonempty overlapping input and
output slice ranges are rejected, even if the overlapping bytes would be
outside the written prefix. Empty and adjacent slices do not overlap.

| Operation | Exact size query | Write into supplied buffer |
| --- | --- | --- |
| Base64 encode | `base64::encoded_len(input_len, mode)` | `base64::encode(src, out, mode)` |
| Base64 decode | `base64::decoded_len(src, mode)` | `base64::decode(src, out, mode)` |
| Percent encode | `percent::encoded_len(src, mode)` | `percent::encode(src, out, mode)` |
| Percent decode | `percent::decoded_len(src, mode)` | `percent::decode(src, out, mode)` |

The explicit mode is required. Return `-22` for malformed input, invalid
mode, negative input length to Base64 sizing, or overlap. Return `-34`
for signed size overflow or insufficient destination capacity. Decode
validates before checking capacity; an invalid input does not look like
an allocation request. All input slice parameters are scoped read-only,
so a caller can also pass `bytes_view(owner)` directly. A convenience
layer returning owned output with recoverable failure is not included;
the existing read-only view and ownership transfer are not a fallible
uninitialized writable view.

### Base64

`use std.base64;` selects [RFC 4648](https://www.rfc-editor.org/rfc/rfc4648)
Base64. Modes are `STANDARD_PADDED`, `STANDARD_UNPADDED`, `URL_PADDED` and
`URL_UNPADDED`. The standard alphabet uses `+/`; the URL-safe alphabet
uses `-_`. Padded mode requires the canonical `=` suffix when the input
has an incomplete final group; unpadded mode rejects any `=`. Both modes
reject whitespace, mixed alphabets, illegal lengths, misplaced padding and
nonzero unused tail bits. For example `Zg==` decodes to `f` in padded
mode, `Zg` does so in unpadded mode, and `Zh==` is rejected. No line
wrapping is emitted.

```zincar
use std.base64;

fn main() i64 {
    var out: [8]u8 = [];
    let count = base64::encode("foo", out, base64::STANDARD_PADDED);
    if (count != 4) { return 1; }
    return 0;
}
```

### Percent bytes

`use std.percent;` operates on one component or form field, **not**
an entire URL or a sequence of fields. `COMPONENT` leaves only RFC 3986
unreserved ASCII bytes (`A-Z a-z 0-9 - . _ ~`) literal. Space encodes
as `%20` and literal `+` decodes as `+`. `FORM` uses the WHATWG
application/x-www-form-urlencoded byte rules: `A-Z a-z 0-9 * - . _`
are literal, space encodes as `+`, and raw `+` decodes as space.
In both modes literal plus encodes as `%2B`, escapes use uppercase
hex digits on output, and the decoder accepts either hex case. The
decoder rejects incomplete or invalid `%HH` but otherwise passes raw
bytes through; an escaped `%2B` decodes to plus in either mode. It does
not decode the resulting bytes a second time, interpret separators, or
perform a character encoding conversion.
## Local TCP readiness (`std.net`)

```zincar
use std.net;
use std.time;

fn main() i64 {
    match (net::probe_loopback(8080, time::duration_ms(150))) {
        case Ready() { return 0; }
        case NotReady() { return 1; }
        case Error(code) { return 2; }
    }
}
```

`probe_loopback(port, timeout)` checks **one IPv4 address, 127.0.0.1, and
one explicit port** between 1 and 65535. It opens a fresh nonblocking
TCP socket, attempts a handshake, and closes the socket. It never writes
application bytes. `Ready` means the TCP handshake completed, not that
an application protocol is healthy. `NotReady` covers connection refusal
and deadline expiry. `Error` carries negative errno for invalid arguments,
OS/clock/close failure, or `UNSUPPORTED` (-38). The operation does not bind
or reserve a port.

The timeout uses the monotonic clock and is not restarted after interrupted
or early waits. Zero allows an immediate connection or a nonblocking poll.
Positive remaining intervals round up to milliseconds for the OS wait;
normal OS scheduling can delay the return. This deadline does not bound
the kernel's execution of nonblocking I/O calls or descriptor cleanup.
The first probe error takes precedence over a close failure; otherwise a
close failure is reported. Close is never retried (the descriptor may be
reused by the caller after close).

Native Linux x86-64 requests nonblocking and close-on-exec atomically.
On native Darwin x86-64 and arm64 the newly opened socket is configured
before use. The Darwin socket-to-close-on-exec transition is not atomic
with a concurrent fork/exec by foreign code; callers embedding the library
in such a process must serialize this transition against foreign spawns.
IR on POSIX uses a noninheritable Python socket. Native Windows x64,
LLVM lowering, and Windows IR explicitly report unsupported. No native
Linux arm64 or Windows arm64 support is promised.

### Copyable local byte values

See [Local byte values and owning snapshots](byte-values.md) for independent copies, retained read-only snapshot ranges, explicit compaction, and the scoped byte-view rules. The existing move-only byte buffer and fixed-capacity operations keep their contracts.

## Portable float standard modules (`std.math`, `std.transcend`, `std.f64_parse`, `std.f32_parse`)

The portable bit-pattern float library modules are selected through the standard
module registry, with their existing module names:

```zincar
use std.math
use std.transcend
use std.f64_parse
use std.f32_parse
```

The normal launchers resolve these from the configured standard root. A release
image or direct `zincar1` caller with `--embedded-std` resolves them, and their
relative include fragments, from the read-only embedded source table; the Linux
and macOS native single-binary drivers enable that table by default for
`build`, `check` and `run`. The table includes `math`, `transcend`, `f64_parse`, `f32_parse`, their relative
include files `float_parse.zcr` and `float_bigint.zcr`, the existing standard
modules, and the internal formatting/clock providers. `float_parse.zcr` and
`float_bigint.zcr` are shared include fragments, not public `std.*` modules;
`f64_format.zcr`, `f32_format.zcr`, and `shortest_decimal.zcr` remain internal
`std.io` providers rather than public `std.f64_format`/`std.f32_format` modules.

- **API names and syntax.** `std.math` exports `f64_abs`, `f64_copysign`,
  `f64_min`, `f64_max`, `f64_floor`, `f64_ceil`, `f64_trunc`, `f64_round`,
  `f64_sqrt`, `f64_fma`, `f32_abs`, `f32_copysign`, `f32_min`, `f32_max`,
  `f32_floor`, `f32_ceil`, `f32_trunc`, `f32_round`, `f32_sqrt`, `f32_fma`.
  `std.transcend` exports `f64_sin`, `f64_cos`, `f64_exp`, `f64_log`, `f64_pow`,
  `f32_sin`, `f32_cos`, `f32_exp`, `f32_log`, `f32_pow`. `std.f64_parse`
  exports `Parse` (`Value(u64)` / `Invalid(i64)`), `parse_bits`, alias
  `f64_parse_bits`, `MAX_SIGNIFICANT_DIGITS = 1000`, `QNAN`, and
  `POSITIVE_INFINITY`; `std.f32_parse` exports the same names with
  `MAX_SIGNIFICANT_DIGITS = 160` and binary32 constants. Every bit API takes
  `u64` words; binary32 uses the low 32 bits and returns zero in bits 32..63.
- **Targets.** Parsing, formatting kernels, and `std.math` are pure-integer
  bit-pattern APIs and work on every backend and target, including targets
  without ordinary float source support. `std.transcend` evaluates ordinary
  binary64 operations internally, so it requires a target with ordinary `f64`
  support (the four-platform Linux/macOS/Windows x86-64 and macOS arm64
  native/LLVM matrix); its binary32 entries require ordinary `f32`/`f64`
  support and widen/narrow once. `std.f32_parse`/`std.f64_parse` and
  `std.math` have no such target requirement.
- **Accuracy.** `std.transcend` guarantees `sin`, `cos`, `exp`, and `log`
  within 2 ULP for binary64 and binary32; `pow` is within 4 ULP for binary64
  and 2 ULP for binary32. `std.math` `sqrt` is correctly rounded
  round-to-nearest-even and `fma` has one exact final round-to-nearest-even
  rounding. Parsing is exact round-to-nearest, ties-to-even with gradual
  underflow/overflow boundaries and byte-offset syntax errors. Results are
  bit-identical across native, LLVM, and the IR interpreter.
- **Selection and override rules.** Repeating a standard selection such as
  `use std.math` is idempotent. Selecting both a public `std.*` module and an
  explicit `--module-source` local module with the same declared module name is
  a duplicate module error; public standard module names are not shadowed.
  Explicit `--module-source` entries still override the internal provider
  modules `f64_format`, `f32_format`, `time_clock`, and `time_wall_clock` for
  `use std.io` and `use std.time`. Relative includes in a local module selected
  with `--module-source` resolve relative to that local file, so existing
  path-based `use math`, `use transcend`, `use f64_parse`, and `use f32_parse`
  tests and local source sets keep working unchanged.

## Binary64 decimal formatting (`lib/f64_format.zcr`)

The formatting kernel is an internal `std.io` provider, not a public
`std.f64_format` module. For ordinary programs use `use std.io` and an f-string
on a binary64 value. Direct kernel calls remain available by listing the shared
source explicitly: `use f64_format` with `--module-source lib/f64_format.zcr`
(or a project manifest). The module formats an IEEE-754 binary64 **bit pattern**
(the `u64` returned by `f64_to_bits`) without floating-point arithmetic, libc,
locale rules, or heap allocation. Because the input is a word, the formatter
works on all targets and backends, including targets without ordinary f64 source
support, and produces identical bytes everywhere. The full canonical text and
rounding contract is in [f64.md](f64.md#binary64-decimal-formatting-kernel).

```zincar
use f64_format

fn main() i64 {
    var out: [f64_format::MAX_BYTES]u8 = [];
    let n = f64_format::format_bits(0x3ff0000000000000, out);
    if (n != 1 || out[0] != 49) { return 1; }
    return 0;
}
```

- `formatted_len(bits)` returns the exact length in `1..24`.
- `format_bits(bits, out)` writes at most `MAX_BYTES` (24) bytes without a
  NUL and returns the count, or `ERANGE` (`-34`) without touching `out` if
  capacity is too small.
- `format_bits_nul(bits, out)` also writes a terminating NUL and requires one
  extra byte, with the same unchanged-on-error rule.
- `write_bits(fd, bits)` formats into a fixed stack buffer and writes all
  bytes, returning `0` or the first negative errno; `EINTR` and short writes
  are retried/continued and zero progress returns `EIO` (`-5`).
- `f64_format_bits` and `write_f64_bits` are spelling aliases.

NaN formats as `nan` regardless of sign or payload; infinities are `inf`
and `-inf`; zeros are `0` and `-0`. Other finite values use the shortest
round-to-nearest-even decimal that reproduces the exact binary64 bit
pattern (closest at a given length, even final digit on an exact decimal
tie), with fixed notation for leading-digit exponents `-4 <= E <= 15` and
otherwise lowercase scientific notation with explicit sign and at least two
exponent digits (`1e-05`, `1e+16`, `5e-324`). The formatter uses bounded
fixed-size stack big integers and never calls `snprintf` or a libc/locale
conversion.

`use std.io` supplies the internal `f64_format` provider and its shared
`shortest_decimal.zcr` include. In an f-string, an ordinary `f64` value is
converted with `f64_to_bits` and written through `f64_format::write_bits`;
`f64_format.zcr` is also present in the embedded release table for that
provider path.

## Binary32 decimal formatting (`lib/f32_format.zcr`)

The formatting kernel is an internal `std.io` provider, not a public
`std.f32_format` module. For ordinary programs use `use std.io` and an f-string
on a binary32 value. Direct kernel calls remain available by listing the shared
source explicitly: `use f32_format` with `--module-source lib/f32_format.zcr`
(or a project manifest). The module formats an IEEE-754 binary32 **bit pattern**
carried in the low 32 bits of a `u64` word (a `u32` pattern widens implicitly;
bits 32..63 are ignored) without floating-point arithmetic, libc, locale rules,
or heap allocation. Because the input is a word, the formatter works on all
targets and backends, including targets without ordinary f32 source support,
and produces identical bytes everywhere. The canonical text, threshold rationale,
and rounding contract are in
[f32.md](f32.md#binary32-decimal-formatting-kernel). On targets where ordinary
`f32` source values exist, `use std.io` supplies this internal provider
automatically and `f"..."` placeholders pass the low 32-bit pattern from
`f32_to_bits` to `f32_format::write_bits`, respecting the bounded output and
negative status contracts. The bit-pattern API remains target-independent and
can be used directly as shown here.

```zincar
use f32_format

fn main() i64 {
    var out: [f32_format::MAX_BYTES]u8 = [];
    let n = f32_format::format_bits(0x3f800000, out);
    if (n != 1 || out[0] != 49) { return 1; }
    return 0;
}
```

- `formatted_len(bits)` returns the exact length in `1..15`.
- `format_bits(bits, out)` writes at most `MAX_BYTES` (15) bytes without a
  NUL and returns the count, or `ERANGE` (`-34`) without touching `out` if
  capacity is too small.
- `format_bits_nul(bits, out)` also writes a terminating NUL and requires one
  extra byte, with the same unchanged-on-error rule.
- `write_bits(fd, bits)` formats into a fixed stack buffer and writes all
  bytes, returning `0` or the first negative errno; `EINTR` and short writes
  are retried/continued and zero progress returns `EIO` (`-5`).
- `f32_format_bits` and `write_f32_bits` are spelling aliases.

NaN formats as `nan` regardless of sign or payload; infinities are `inf`
and `-inf`; zeros are `0` and `-0`. Other finite values use the shortest
round-to-nearest-even decimal that reproduces the exact binary32 bit
pattern (closest at a given length, even final digit on an exact decimal
tie), with fixed notation for leading-digit exponents `-4 <= E <= 8` and
otherwise lowercase scientific notation with explicit sign and exactly two
exponent digits (`1e-05`, `1e+09`, `1e-45`, `3.4028235e+38`). The shared
bounded stack big-integer engine is in `lib/shortest_decimal.zcr`; the
longest output is 15 bytes, for example `-1.28031695e-36` or
`-0.000106920765`.

`use std.io` supplies both `f64_format` and `f32_format` (and their shared
`shortest_decimal.zcr` include) from the configured standard root. In an
f-string, an ordinary `f32` value is converted with `f32_to_bits` and written
through `f32_format::write_bits`; on targets without ordinary `f32` support
the placeholder is rejected with the ordinary-f32 target restriction.


## Binary64 decimal parsing (`lib/f64_parse.zcr`)

Select the public standard module with `use std.f64_parse` (resolved from the
configured `--stdlib-root` or an embedded table). Existing explicit local source
sets keep working with `use f64_parse` and
`--module-source lib/f64_parse.zcr` (or a project manifest). The module parses
strict decimal text from a `scoped readonly u8[]` into an exact binary64 bit pattern
using bounded stack big integers; it does not use host floating point, libc
`strtod`, locale state, or heap allocation. It is available on every target
and backend. Its relative includes `lib/float_parse.zcr` and
`lib/float_bigint.zcr` resolve from the same standard root (or embedded table)
and are not public `std.*` modules.

```zincar
use std.f64_parse

fn f64_roundtrip(src: scoped readonly u8[]) i64 {
    match (f64_parse::parse_bits(src)) {
        case Value(bits) { if (bits != 4609434218613702656) { return 1; } }
        case Invalid(_) { return 2; }
    }
    return 0;
}
```

- `parse_bits(src)` and alias `f64_parse_bits(src)` return
  `f64_parse::Parse.Value(bits: u64)` or `Parse.Invalid(offset: i64)`.
- Grammar: optional sign, finite digits with optional single decimal point
  and optional `e`/`E` exponent (at least one digit overall), or
  ASCII-case-insensitive `inf`/`infinity`/`nan` with optional sign. No
  whitespace, underscores, hex floats, or NaN payloads. Malformed offsets point
  at the first invalid or missing byte.
- Rounding is exact round-to-nearest, ties-to-even with gradual subnormal,
  overflow-to-infinity, underflow-to-zero and signed-zero/NaN rules. It
  retains up to 1000 significant digits plus a sticky flag (enough for every
  binary64 midpoint), handles arbitrary-length inputs, and round-trips all
  canonical text from `lib/f64_format.zcr`.
- Constants: `MAX_SIGNIFICANT_DIGITS = 1000`, `QNAN =
  0x7ff8000000000000`, `POSITIVE_INFINITY = 0x7ff0000000000000`.
- Shared include engines: `lib/float_parse.zcr` and `lib/float_bigint.zcr`.
  Full contract: [f64.md](f64.md#binary64-decimal-parsing-kernel).

## Binary32 decimal parsing (`lib/f32_parse.zcr`)

Select the public standard module with `use std.f32_parse`, or keep an explicit
local source with `use f32_parse` and `--module-source lib/f32_parse.zcr`.
Same grammar, API (`Parse.Value` / `Parse.Invalid`), error offsets, exact
ties-to-even rounding, and target independence as `f64_parse`, with the
binary32 pattern in the low 32 bits and bits 32..63 zero. Uses at most 160
significant digits plus sticky (every binary32 midpoint has fewer than 115
significant decimal digits). `MAX_SIGNIFICANT_DIGITS = 160`,
`QNAN = 0x7fc00000`, `POSITIVE_INFINITY = 0x7f800000`; aliases
`f32_parse_bits`. Full contract:
[f32.md](f32.md#binary32-decimal-parsing-kernel).

## Deterministic math kernels (`lib/math.zcr`, `lib/transcend.zcr`)

`lib/math.zcr` defines target-independent, pure-integer bit APIs for both
binary64 (`f64_*`) and binary32 (`f32_*`), using `u64` words (binary32 uses
low 32 bits, returns high bits zero). Select it with `use std.math`
(`use math` with `--module-source lib/math.zcr` remains available for an
explicit local source set):

- Exact sign/ordering: `f64_abs`, `f64_copysign`, `f64_min`, `f64_max` (and
  `f32_*`). `min`/`max` ignore a single NaN, return canonical quiet NaN for
  two NaNs, and order `-0` below `+0`.
- Integer rounding: `f64_floor`, `f64_ceil`, `f64_trunc`, `f64_round` (and
  `f32_*`). `round` ties away from zero; NaN/infinity/signed zero preserve
  input bits where applicable.
- `f64_sqrt`/`f32_sqrt` correctly rounded round-to-nearest-even; NaN and
  negative finite inputs return canonical quiet NaN, `±0` preserve sign,
  `+inf` stays `+inf`.
- `f64_fma`/`f32_fma` compute `a*b+c` with one exact final rounding using
  the shared base-2^32 big-integer engine; invalid `0*inf` produces canonical
  quiet NaN and exact cancellation produces `+0` under round-to-nearest-even.

`lib/transcend.zcr` defines `f64_sin`, `f64_cos`, `f64_exp`, `f64_log`,
`f64_pow` and `f32_*` bit APIs with one shared pure-Zincar algorithm on the
four-platform ordinary-f64 matrix, no libm, and no target-specific paths.
Select it with `use std.transcend`. It requires a target with ordinary `f64`
support; explicit local source sets can still use `use transcend` with
`--module-source lib/transcend.zcr`. Accuracy contract: 2 ULP for `sin`,
`cos`, `exp`, `log` (binary64 and binary32); `pow` 4 ULP binary64 and 2 ULP
binary32. Special values and `pow` negative/integer rules are exact; results
are bit-identical across native, LLVM and IR interpreter. Both `std.math` and
`std.transcend` include `float_bigint.zcr` relative to the selected standard
root/embedded table; that include fragment is not a public `std.*` module.
Full details and non-goals (no long double, no fenv/rounding modes, no implicit
mixing, no softfloat hot-arithmetic fallback):
[f64.md](f64.md#deterministic-math-kernels-libmathzcr-libtranscendzcr) and
[f32.md](f32.md).

## Hash table (`std.hashmap`)

`use std.hashmap` selects an open-addressing `i64 -> i64` table with linear
probing, a multiplicative 64-bit mix, tombstones, and caller-owned storage. The
layout is a 32-byte header followed by one state byte per slot, a key array and
a value array; capacity must be a power of two at least 16. The safe API takes a
whole `u8[]` buffer:

- `capacity_for(items)` returns the next power-of-two capacity for `items`
  entries (about 1.5x headroom, minimum 16), or `-1` on overflow.
- `bytes_for_cap(cap)` returns `32 + cap * 17`, or `-1` for invalid `cap`.
- `init(buf, cap)` initializes the header and clears slot states; `put(buf, key,
  value)` returns `1` inserted, `0` updated, `-1` full/invalid; `add(buf, key,
  delta)` returns the new value; `get(buf, key, dflt)`, `has(buf, key)`,
  `del(buf, key)`, `len(buf)`, `capacity(buf)`, and `clear(buf)` complete the
  API. Invalid handles return `-1`/the fallback; safe operations validate the
  buffer extent and header before raw access.
- `add_dense(buf, key, delta)` is the append-only hot path for a freshly
  initialized table with no tombstones and at least one empty slot. It avoids
  tombstone bookkeeping and still maintains `len`; `add_dense_raw(base, key,
  delta)` is its raw-address form.
- `put_raw`, `add_raw`, `add_dense_raw`, `get_raw`, `has_raw`, `del_raw`,
  `init_raw`, `clear_raw`, `len_raw`, and `capacity_raw` expose the same
  operations through an `i64` base address for callers that own a raw mapping
  (for example a large benchmark table). Those `unsafe` functions require a
  valid initialized table.

## Regular expressions (`std.regex`)

`use std.regex` selects a small compiled byte-pattern engine. It supports
literal bytes, escaped literals such as `\|`, `.`, character classes (`[abc]`,
`[a-z]`, negated `[^x]`), concatenation, alternation (`|`), grouping for
precedence, and greedy `*`, `+`, and `?` quantifiers. Quantifiers apply to
single-byte atoms; `?` also applies to groups, and `*`/`+` on groups are
accepted when the group cannot match empty.

- `PROG_BYTES` is the minimum size of a caller-owned `u8[]` program buffer
  (96-byte header plus up to 256 instructions of 40 bytes).
- `compile(pattern, prog)` accepts a scoped byte view/string literal and returns
  `0` or a negative error (`-1` short program buffer, `-2` too many
  instructions, `-3` malformed pattern or unsupported quantified-empty group).
  The compiled program stores a 256-bit first-byte filter plus a 256-bit Bloom
  filter over the first 8 bytes (falling back to 4, 3, 2 bytes, or the
  first-two-byte relation for patterns with loops/classes that prevent a fixed
  prefix) for fast scanning. Order-8 patterns use a dedicated fixed-width scan;
  order-2/3/4 patterns check the first-byte mask before hashing the prefix. The
  filters never change match results; they only skip starts that cannot match.
- `find(src, prog, start, stack)` returns `Match.Found(start, end)`,
  `Match.None()`, or `Match.Error(code)`; `src` is a mutable byte view and
  `stack` is caller-owned `i64[]` backtrack storage. `count(src, prog, stack)`
  counts non-overlapping leftmost matches. `replace_all(src, prog, replacement,
  dst, stack)` writes the globally replaced bytes into `dst` and returns the
  output length, or a negative error (`-34` short destination, `-2` stack
  overflow, `-3` invalid program).
- `find_raw`, `count_raw`, and `replace_all_raw` take raw byte addresses and a
  length for large caller-owned buffers; raw callers supply the same compiled
  program and stack. Empty matches are supported: search attempts the empty
  match at each position, and global replacement copies one source byte and
  advances to avoid looping.
