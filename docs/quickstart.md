# Your first Zincar program

Start with a source checkout and record its exact revision:

```sh
git clone https://github.com/Schallophy/zincar.git
cd zincar
git rev-parse HEAD
```

The standalone installer on Linux
x86-64, Apple Silicon and Windows x64 (Git Bash plus PowerShell 7) does not
require Python or an existing Zincar compiler. Clang is needed only at the
hosted driver build (Windows also needs lld and the Windows SDK):

```sh
mkdir -p "$HOME/.local/bin"
sh tools/bootstrap.sh --install-to "$HOME/.local/bin"
```

This uses a matching, previously verified local cold export or performs cold
verification, then publishes one verified executable without
changing PATH or overwriting a different file. There is no need to run
`--cold` beforehand; if you already ran it, installation can reuse the verified
result. Add `--verbose` for detailed build output. Use
`zincar check`, `zincar build` and `zincar run` when its directory is on PATH.
Otherwise invoke the executable by its full path, or add the directory to the
current shell with `export PATH="$HOME/.local/bin:$PATH"`.
The examples below also describe the checkout launcher, which is needed
for development commands and Intel Mac installation. Checkout tooling needs
no Python runtime. Checkout installation is local to the checkout, under `.build/`,
and does not install a system command, change your PATH, or require pip. On
POSIX, after installation you may add the checkout's `bin/` to your PATH or
link `bin/zincar` into an existing PATH directory. Keep the checkout with
its installed tools; when Clang is available on Linux x86-64 or Apple Silicon,
the installer also builds the standalone native driver and `bin/zincar`
dispatches supported commands to it. Without Clang, installation still
succeeds and uses the source launcher and installed JIT path.

Keep the printed commit ID if you want someone else to reproduce your build.
Create `first.zcr` in this directory. The file is a complete program:

```zincar doctest=hello
use std.io

fn main() i64 {
    if io::println("Hello, Zincar!") != 0 { return 1; }
    return 0
}
```

`use std.io` makes the standard input/output module available, and
`main` is where the program starts. A successful run prints one line
and returns exit status 0.

### Standalone executable

With the verified standalone executable on PATH:

```sh
zincar --version
zincar run first.zcr
zincar check first.zcr
zincar build first.zcr -o first
```

On Windows, use `-o first.exe` for the built program. If the selected
installation directory is not on PATH, invoke its `zincar` (`zincar.exe`
on Windows) by full path instead. The standalone driver supports these
commands without the source checkout, Clang or Python at runtime.

### Checkout launcher: Linux x86-64 and macOS

Run these commands from a POSIX shell:

```sh
sh tools/bootstrap.sh --install
./bin/zincar build first.zcr -o first
./first
```

On Apple Silicon macOS and Linux x86-64, `./bin/zincar run first.zcr` runs a single file through
the installed native JIT with optimization enabled by default, without creating a cache or
executable. On Windows x64, `.\bin\zincar.cmd run first.zcr` runs the same installed JIT path.
When a valid standalone native driver is installed and current on Linux/macOS, `bin/zincar`
is a shell entry that validates and dispatches `build`, `check`, `run` (including `--native`
and `--cache`), `emit-elf-asm`, `emit-macho-asm`, `emit-c-abi`, `stack-report`,
`rebootstrap`, `--backend=llvm` builds, `run --native --backend=llvm`, `test` (including
`--cached` and CI strict partitions) and project `zincar.pkg` defaults for
build/check/run/emit/stack-report/emit-c-abi without invoking Python. The launcher
file itself is POSIX shell; when no installed native driver is usable it uses the
native source tool helper `tools/checkout-tools.sh`. Source-JIT execution uses
native hosts on Linux x86-64/AArch64 and both macOS architectures, with installed
manifests validated by `tools/jit-status.sh`. On Windows x64, build the standalone
`zincar.exe` candidate with `sh tools/package-native.sh build --from-source` in Git Bash.
`./bin/zincar run --cache first.zcr` is the explicit opt-in
repeat-run cache described in [the installed JIT contract](jit-run.md#opt-in-repeat-run-cache).
Use `./bin/zincar run --native first.zcr` for the legacy build-and-run path. To
display usage, use `./bin/zincar --help`. See [the installed JIT contract](jit-run.md).
[Native driver](native-distribution-plan.md): Linux x86-64, Apple Silicon macOS and
Windows x64; one native executable for build/check/run with embedded standard-library
sources, plus versioned packaging and SHA-256 verification.

For a guide and reference that work offline, install the optional native
[`zincar-doc` viewer](development/offline-doc.md).

### Checkout launcher: Windows x64

With Clang/lld and the Windows SDK available for source installation, run
these commands from PowerShell in the checkout root:

```powershell
pwsh -NoProfile -File tools/bootstrap.ps1 -Install
.\bin\zincar.cmd build first.zcr -o first.exe
.\first.exe
$LASTEXITCODE
```

For usage, run `.\bin\zincar.cmd --help`.
Alternatively, `.\bin\zincar.cmd run first.zcr` runs the file through
the [installed Windows JIT](jit-windows.md) without creating an executable.
A standalone Windows single-binary `zincar.exe` candidate can also be built and
verified with `sh tools/package-native.sh build --from-source` / `verify` from Git Bash (Clang/lld
and the Windows SDK are build-time prerequisites); see
[native distribution prerequisites](native-distribution-plan.md).

## Checking mode

Zincar checks programs by default. Raw operations such as direct address
access require an explicit `unsafe` block. `--safe` explicitly selects the
same checked mode; `--raw` selects unchecked mode for legacy low-level code.
Checking is not a runtime sandbox or a guarantee of general memory safety.

Both launchers accept either option for builds, emission and runs,
including native and JIT runs. POSIX `check` accepts either too. Do not mix
them on one command. Optimization is independent of checking mode and runs by
default; pass `--no-opt` to disable the optimization passes for debugging or
unoptimized baselines, while `--opt` remains accepted. To pass
`--safe` or `--raw` to a script rather than the compiler, put it after
the run command's `--` separator. Re-run source installation to update
installed JIT tools when upgrading.

Default and explicit checked builds share cache entries in the source-launch build path;
neither reuses an unchecked entry. The dispatched standalone native driver builds the requested
output directly without a sidecar build cache. New code should use checked APIs and keep `unsafe`
scopes small. Prefer `--raw` only when deliberately running legacy code.
For the precise boundary of checked guarantees (bounds traps, the raw
boundary, frame/view provenance, owners and scoped borrows, library handle
validation, and what remains convention) see the
[memory-safety guarantee boundary](../spec/memory-safety.md).

## Values, views, and errors

`let` prevents rebinding, while `var` declares a local that may be reassigned.
Zincar has no `:=` short declaration. For a local record such as `Point { x: 1 }`,
`let copy = point;` copies the record's value; a `let` record's fields
cannot be assigned. A fixed array owns its elements; `T[]` is a writable
view and `readonly T[]` is a read-only view over existing elements, without
copying them. A writable `var` array converts to `T[]` implicitly, and a range
keeps the source's capability:

```zincar
var bytes: [1]u8 = [65];
let view = bytes[0..len(bytes)]; // u8[], writable view of bytes
view[0] = 66;                    // bytes[0] is now 66
let ro: readonly u8[] = bytes;   // read-only view
```

Conditional expressions select one branch with `true_value if condition else
false_value`. The condition is evaluated once, only the selected branch runs,
and both branches have the same static result type (integer/`bool` scalars,
`str`, pointers, or `T[]`/`readonly T[]` views):

```zincar
let label = "negative" if value < 0 else "nonnegative";
let limit: i64 = high if flag else low;
```

Parenthesize a conditional used as a condition or in a nested condition:
`if (a if ready else b) { ... }`. Records, enums, aggregates and float results
are rejected; use an ordinary `if`/`else` with a typed binding for those.

A `str` value is a NUL-terminated address; direct `str` indexing is a raw
pointer operation in `--safe` mode. Use `str_view(...)` for checked byte
access, as described below. Struct fields like `str`, pointers, and views
require a pointer-based struct (`*Struct`), not a by-value record.

For checked `?` propagation, use `use std.option;` or
`use std.result;` with `--safe`. A carrier selected from your own listed
module still works with explicit `match`; it does not
enable `?`. The [language spec](../spec/v0.md#checked-early-return-bindings)
explains which functions and bindings support propagation.

`std.option` and `std.result` are optional imports. `option::some(value)`
infers the payload type from its argument; absence uses the explicit full
constructor, such as `option::Option<i64>.None()`. Result constructors also
spell out both payload types: `result::Result<i64,i64>.Ok(count)` and
`result::Result<i64,i64>.Err(-5)`. Explicit generic type arguments are not
part of call syntax, so cast the payload or bind it with a typed annotation
when the type would otherwise be ambiguous. `match` is exhaustive and may
omit selector parentheses like `if` and `while`:

```zincar
use std.option
use std.result

fn find_positive(value: i64) option::Option<i64> {
    if (value <= 0) { return option::Option<i64>.None(); }
    return option::some(value);
}

fn check(value: i64) result::Result<i64,i64> {
    match find_positive(value) {
        Some(found) => return result::Result<i64,i64>.Ok(found)
        None() => return result::Result<i64,i64>.Err(-22)
    }
}
```

A match selector is required after `match`: write `match value { ... }`, not
`match { ... }`. Each arm is `Variant(bindings) => statement` or
`Variant(bindings) => { ... }` for multiple statements; a single-statement arm
ends at the line end or `;`, so no braces or semicolon are needed. A
zero-payload variant may omit `()`: `None => ...` and `None() => ...` are
equivalent. Parenthesized selectors such as `match (value) { ... }` remain
valid, and the older `case Variant() { ... }` arm form is still accepted.
Wrap an outer record literal selector in parentheses, as in
`match (Point { x: 1 }.kind) { ... }`.

A call written `receiver.name(args...)` (or `receiver.module::name(args...)`
for a module function) is static method-call sugar for the existing function
or builtin call `name(receiver, args...)`; the receiver is evaluated once and
before the arguments. It does not add dynamic dispatch, traits, or method
values. See the [method-call rules](../spec/v0.md#328-static-method-calls)
and [`examples/methods.zcr`](../examples/methods.zcr).

Numeric conversions are explicit. Implicit conversions are limited to
provably lossless widening (`uN -> uM`, `iN -> iM`, `uN -> iM` with strictly
greater width, and `bool -> integer`) plus in-range literals. Use
`value.trunc_u8()` (or `trunc_u8(value)`) for intentional low-bit truncation
and `value.checked_u8()` (returning `Option<u8>`) to check a value's range
before storing it; see the [integer width contract](../spec/v0.md#323-integer-width-contract).
Integer-to-bool destinations require an explicit comparison such as `n != 0`.

Compound assignments (`+=`, `-=`, `*=`, `/=`) work on every integer scalar
destination width (`i8` through `u64`; `bool` is excluded), including writable
locals, `mut` value parameters, globals, record fields, and indexed array or
slice elements. The destination type `T` also determines the right-operand
conversion (`x += y` requires `y` to follow the same lossless-only matrix at
`T`) and the arithmetic: `+ - *` wrap modulo `2^N` at `T`, while `/=` uses
signed or unsigned truncating division and traps before writing on a zero
divisor or signed `MIN_T / -1`. See
[compound assignment](../spec/v0.md#compound-assignment) and
[the integer width contract](../spec/v0.md#323-integer-width-contract).

### Typed integer literals

Decimal and hexadecimal integer literals may carry an adjacent scalar type
suffix: `i8`, `i16`, `i32`, `i64`, `u8`, `u16`, `u32`, or `u64`.

```zincar
const MASK = 0xFFFFFFFFFFFFFFFFu64;       // u64 max
const I64_MIN = -9223372036854775808i64; // i64 minimum
const SMALL: u8 = 255;                   // optional typed const
fn values() {
    let bits = 0x8000000000000000i64;    // signed hex bit pattern: i64::MIN
    let top = 0xFFFFFFFFFFFFFFFFu64;     // unsigned 64-bit all ones
}
```

Unsuffixed literals keep the original i64 range rule. A suffixed literal has
the suffix's static type and exact 64-bit bits: unsigned suffixes accept
`0..2^W-1` in decimal or hex; decimal signed suffixes accept the signed range
with a direct leading `-` for the minimum; hexadecimal signed suffixes spell a
`W`-bit two's-complement pattern (`0xFFi8` is `-1`). Out-of-range and malformed
suffixes are rejected, and suffixed literals follow the normal lossless
conversion matrix at typed destinations rather than contextual re-targeting.
Module `const` declarations may omit the type (the initializer's static type is
preserved, including suffix/`u64` types) or write `const NAME: T = expr;`
with a scalar integer or `bool` annotation. See the
[lexing rules](../spec/v0.md#1-lexing) and
[`const` rules](../spec/v0.md#313-const) for the exact contract.

Ordinary `f64` and `f32` scalar values are available across the four-platform
matrix (Linux x86-64, Intel macOS, macOS arm64 and Windows x86-64) on native
and LLVM backends, as described in [`spec/f64.md`](../spec/f64.md) and
[`spec/f32.md`](../spec/f32.md). They do not mix implicitly with integers,
`bool` or each other; use the explicit typed conversion builtins. Fixed arrays
(`[N]f64`) and views (`f64[]` / `readonly f64[]`) are ordinary standalone
types, so numeric loops can index them directly instead of storing bit
patterns:

```zincar
fn mean(xs: readonly f64[]) f64 {
    var total = f64_from_i64(0);
    var i = 0;
    while (i < len(xs)) {
        total = total + xs[i];
        i = i + 1;
    }
    return total / f64_from_i64(len(xs));
}
```
Both format in f-string placeholders on their supported targets through the
canonical bit-pattern kernels `lib/f64_format.zcr` and `lib/f32_format.zcr`.
For deterministic bit-pattern parsing use `use std.f64_parse` /
`use std.f32_parse` (exact decimal to bits with byte-offset errors, no host
floating point); deterministic bit-pattern math and fused multiply-add are in
`std.math`, and `use std.transcend` provides sin/cos/exp/log/pow with
documented ULP bounds on ordinary-f64 targets. These standard modules are
resolved from the configured standard root and are also in the native
single-binary driver's read-only embedded table; the formatting kernels
remain internal to `std.io` (their direct `--module-source` local form still
works for low-level kernel tests).

For command-line arguments, write `use std.args` and use `args::count()`
and `args::get(index)`; index 0 is the program name when present. You
do not need an unsafe startup-address reader in an ordinary program.
An out-of-range index returns null. See the
[standard library contract](../spec/stdlib.md) for argument lifetime and
host behavior.

`io::STDIN`, `io::STDOUT`, and `io::STDERR` are descriptors `0`, `1`, and `2`.
`io::read(fd, buffer)` performs one read, may return a short count, returns
`0` at EOF, and returns a negative error on failure; loop with a remaining
subview until EOF or the wanted size and retry `-4` on EINTR.
`io::write_all(fd, bytes)` writes the entire byte view, retrying short writes
and EINTR; it returns the number of bytes written, which equals `len(bytes)` on
success (`0` for an empty view), or a negative I/O error. A failed
`io::write_all` returns the error and may already have written a prefix, so
test `< 0` or compare with `len(bytes)`. `io::write_text`, `io::write_line`,
`io::print`, `io::eprint`, `io::println`, `io::eprintln`, and
`io::write_bytes_line` return `0` on success or a negative I/O error.

A `str` is a NUL-terminated address, not a length-bearing view. Direct
`text[i]` indexing is a raw pointer subscript and requires `unsafe` under
`--safe`; pass `str_view(text)` directly to a `scoped readonly u8[]`
parameter for checked byte access (for literals, `args::get`, and immutable
local aliases). For checked integer text parsing, write a loop over
`str_view(text)` bytes or use the local `decimal` module (`use decimal` with
`--module-source lib/decimal.zcr`); see
[checked decimal integers](../spec/stdlib.md#checked-decimal-integers).

## Formatted output with f-strings

After `use std.io`, an f-string `f"..."` formats expressions directly into
`io::print`, `io::println`, `io::eprint`, `io::eprintln`, `io::write_text`,
or `io::write_line`. The same templates append directly to the growable safe
builders with `text_append(owner, f"...")` and `bytes_append(owner, f"...")`;
those builder forms need no `std.io` import for integer, `bool`, and `str`
placeholders (float placeholders use the providers supplied by `use std.io`).
Builder literals preserve embedded NUL bytes, and a failed append leaves the
owner unchanged. Plain `"..."` strings never interpolate, and an f-string is
not a `str` value: it may appear only in those sink calls or as the direct
second argument of `text_append`/`bytes_append`.

```zincar
use std.io

fn main() i64 {
    let count: u16 = 3;
    let message = text();
    if (text_append(message, f"count = {count}, next = {count + 1}") != 0) { return 1; }
    if (io::write_bytes_line(io::STDOUT, text_view(message)) != 0) { return 2; }
    return 0;
}
```

Supported expression types are signed and unsigned integers (decimal),
`bool` (`true`/`false`), `str`, and `f64`/`f32` (canonical decimal text through
their bit-pattern kernels, on targets where the ordinary float type is
available; `f32` uses fixed notation for leading-digit exponents `-4..8` and
at most 15 bytes).
`{{` and `}}` print literal braces.
There are no format specifiers such as `{x:d}` or width/alignment controls.
All placeholder expressions are evaluated left to right before the template
writes its literal and formatted segments left to right; the call returns 0
or a negative I/O error. Builder appends also return 0, `-84` for malformed
Text UTF-8 (leaving the owner unchanged), `-34` for overflow/capacity, or the
allocator's negative error. See the [language specification](../spec/v0.md#329-formatted-output-templates-f-strings)
and [standard library contract](../spec/stdlib.md#f-string-formatted-output-stdio).

## Read a compiler diagnostic

From the checkout root, save each example as its indicated file and try to
build it with the same command as above, substituting its filename.
Errors point to `file:line:column`; the command returns a nonzero status.

In `undefined.zcr`:

```zincar doctest=undefined
fn main() i64 { return missing; }
```

The compiler reports `undefined.zcr:1:24: semantic error: undefined variable missing`.
Define `missing` first or return an existing value.

Statements on separate lines can omit the semicolon. Keep the semicolon
when writing a single-line function body, as above.

On Linux and macOS you can use `./bin/zincar check file.zcr` to check a
program without writing an executable.

## Query the compiler

Use `zincar inspect ENTRY` to check a source entry and get its result as JSON.
Add `--symbol=MODULE::FUNCTION` to find a definition or
`--callers=MODULE::FUNCTION` to find its direct call sites. Use an unqualified
name for a function declared outside a named module.

From a checkout, try the [three-file example](../examples/inspect/app.zcr):

```sh
./bin/zincar inspect examples/inspect/app.zcr \
  --module-source examples/inspect/reader.zcr \
  --module-source examples/inspect/fallback.zcr \
  --callers=reader::next
```

The result includes the two calls to `reader::next` on the same line in
`app.zcr`, with separate columns. Change `--callers` to `--symbol` to get the
declaration and signature. Without either option, the command reports
whether the source passed frontend checks. A source error includes the first
diagnostic and its original file location. See the
[JSON contract](../spec/v0.md#machine-readable-source-inspection).

## Tests and upgrades

Run `./bin/zincar test docs` on POSIX to check this page. The native
extractor reads the named Markdown fences. The test checks the first
program's output and the undefined-variable diagnostic, using the exact
source shown above.

- **Linux/macOS:** `sh tools/bootstrap.sh --install` builds and installs
the compiler, assembler, installed script tools, and (when Clang is available)
the standalone native driver on Linux x86-64 and Apple Silicon.
List suites with `./bin/zincar test --list`. Run the strict
  suite and trust checks with `./bin/zincar test --trust`.
  The full suite uses host developer tools such as Clang; see the repository's
  [workflows](../.github/workflows) and [macOS notes](../MAC.md).
- **Windows:** `pwsh -NoProfile -File tools/bootstrap.ps1 -Install` installs the
  checkout tools, and `pwsh -NoProfile -File tools/bootstrap.ps1 -Cold` runs the
  native source bootstrap. Build and run examples through `.\bin\zincar.cmd`.

To upgrade or compare revisions, use a **fresh checkout** at a chosen commit,
repeat the install above and rebuild your program. This keeps the old
checkout and its compiled tools available if you need to compare or go back:

```text
git clone https://github.com/Schallophy/zincar.git zincar-next
cd zincar-next
git checkout --detach YOUR_COMMIT_SHA
```

To reproduce the compiler itself from source without reusing installed
tools, run `sh tools/bootstrap.sh --cold` on Linux x86-64 and either native Mac
architecture, or `pwsh -NoProfile -File tools/bootstrap.ps1 -Cold` on Windows
x64. This verifies source-only native bootstrap without installing the CLI;
the native entries also support `--install` (Windows `-Install`), `--audit`
(`-Audit`), `--toolchain` (`-Toolchain`), `--verify-sources`
(`-VerifySources`), `--manifest-only` (`-ManifestOnly`) and `--verbose`
(`-VerboseOutput`) (see the [bootstrap specification](../spec/bootstrap.md)).
